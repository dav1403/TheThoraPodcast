#!/usr/bin/env python3
"""
verify_platform_titles.py

Cross-checks episode TITLES between the site's own feeds (the source of truth,
generated from YouTube and served at thetorahpodcast.net) and what podcast
platforms actually display. When David edits a title, the site updates
immediately but Apple/Spotify may keep serving the OLD title from their cache
until they re-ingest the RSS feed — this script surfaces those stale titles so
they can be re-pushed / refreshed.

Source of truth
---------------
Per channel we read feeds/<slug>.entries.json (falling back to the RSS
feeds/<slug>.xml). Each episode is keyed by its YouTube video_id, which is also
the RSS <guid> and therefore the `episodeGuid` Apple exposes — giving a reliable
join across the two sides.

Platforms
---------
- Apple Podcasts: uses the PUBLIC iTunes Lookup API (no key required):
    https://itunes.apple.com/lookup?id=<applePodcastId>&entity=podcastEpisode&limit=200
  The Apple podcast id is parsed from channels.json → platforms.apple
  (".../id<NUMBER>") or an explicit "apple_podcast_id" field on the channel.
  iTunes returns at most a few hundred recent episodes per show, so only recent
  episodes are compared — which is exactly where stale-title problems appear.
- Spotify: the Web API with an OAuth client-credentials token (no user login).
  Needs SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET in the environment; otherwise
  Spotify is skipped with a note. The show id comes from channels.json →
  platforms.spotify (".../show/<ID>"). Spotify exposes no RSS guid, so each
  Spotify episode is joined to a site episode by release date (+-1 day) and the
  closest duration. Episodes that cannot be joined are counted, never flagged.
  Network errors, HTTP 429 (Retry-After honoured), an unknown show or a bad
  token are reported as explicit WARNINGS (and counted as "not compared"), never
  as a silent pass. Rejected credentials (400/401/403) are a hard error (exit 2).
  Neither the credentials nor the token are ever printed (the repo is public).

Exit codes
----------
  0  all compared titles match (or nothing to compare)
  1  at least one title mismatch was found (also writes a summary + GHA output)
  2  a hard error (bad config, Spotify credentials rejected) prevented the check

Stdlib only — no external dependencies, so it runs unchanged in GitHub Actions.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

from date_titles import is_date_title

# Print UTF-8 regardless of the host console encoding (Windows cp1252 would
# otherwise crash on Hebrew/accented titles). No-op on already-UTF-8 consoles.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
CHANNELS_FILE = REPO_ROOT / "channels.json"
FEEDS_DIR = REPO_ROOT / "feeds"

UA = {"User-Agent": "ttp-title-verify/1.0 (+https://thetorahpodcast.net)"}
ITUNES_LOOKUP = "https://itunes.apple.com/lookup"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API = "https://api.spotify.com/v1"
SPOTIFY_MARKET = "US"          # same storefront as the Apple links
SPOTIFY_MAX_EPISODES = 200     # recent episodes only, like Apple
SPOTIFY_MAX_RETRY_AFTER = 60   # seconds; longer waits are reported, not slept
SPOTIFY_RETRIES = 2

# Indirections so the unit tests can replace network and sleeping.
_urlopen = urllib.request.urlopen
_sleep = time.sleep


class SpotifyAuthError(Exception):
    """Credentials were rejected by Spotify (hard error, never a silent skip)."""


def norm_title(s: str) -> str:
    """Normalize a title for comparison: NFC, collapse whitespace, strip zero-width
    chars and surrounding quotes/spaces, casefold. Small cosmetic differences
    (curly vs straight quotes, doubled spaces) should NOT count as a mismatch —
    only a genuinely different title should."""
    if not s:
        return ""
    # The site feeds store HTML-escaped titles (&#39; &quot; &amp; …) while
    # platforms display the decoded character — decode before comparing so those
    # do not read as false "stale title" mismatches.
    s = html.unescape(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("​", "").replace("﻿", "")
    # unify quote/dash variants
    s = s.translate({
        0x2018: 0x27, 0x2019: 0x27, 0x201C: 0x22, 0x201D: 0x22,
        0x2013: 0x2D, 0x2014: 0x2D, 0x00A0: 0x20,
    })
    # Apple/Spotify treat "<...>" as markup and silently drop the angle brackets
    # (and sometimes their content), so a bare "<" in a title can never match.
    # Remove angle-bracket characters on both sides so only real wording
    # differences — the stale-title case we care about — are flagged.
    s = s.replace("<", "").replace(">", "")
    s = re.sub(r"\s+", " ", s).strip().strip("\"'").strip()
    return s.casefold()


def http_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def load_site_titles(slug: str) -> dict[str, str]:
    """Return {video_id: title} for a channel from its .entries.json (preferred)
    or its generated RSS .xml. The site feed is the source of truth."""
    ej = FEEDS_DIR / f"{slug}.entries.json"
    if ej.exists():
        entries = json.loads(ej.read_text(encoding="utf-8"))
        out = {}
        for ep in entries:
            vid = ep.get("video_id")
            title = (ep.get("title") or "").strip()
            if vid and title:
                out[vid] = title
        return out

    xml = FEEDS_DIR / f"{slug}.xml"
    if xml.exists():
        root = ET.fromstring(xml.read_bytes())
        out = {}
        for item in root.findall(".//item"):
            guid_el = item.find("guid")
            title_el = item.find("title")
            guid = (guid_el.text or "").strip() if guid_el is not None else ""
            title = (title_el.text or "").strip() if title_el is not None else ""
            if guid and title:
                out[guid] = title
        return out
    return {}


def apple_podcast_id(ch: dict) -> str | None:
    if ch.get("apple_podcast_id"):
        return str(ch["apple_podcast_id"])
    url = (ch.get("platforms") or {}).get("apple") or ""
    m = re.search(r"/id(\d+)", url)
    return m.group(1) if m else None


def fetch_apple_episodes(podcast_id: str, limit: int = 200) -> list[dict]:
    """Return [{'guid': episodeGuid, 'title': trackName}, ...] from iTunes lookup."""
    qs = urllib.parse.urlencode({
        "id": podcast_id, "entity": "podcastEpisode", "limit": str(limit),
    })
    data = http_json(f"{ITUNES_LOOKUP}?{qs}")
    eps = []
    for r in data.get("results", []):
        if r.get("wrapperType") == "podcastEpisode" or r.get("kind") == "podcast-episode":
            guid = (r.get("episodeGuid") or "").strip()
            title = (r.get("trackName") or "").strip()
            if guid and title:
                eps.append({"guid": guid, "title": title})
    return eps


def check_channel_apple(ch: dict) -> tuple[list[dict], str | None]:
    """Compare Apple titles vs site titles for one channel.
    Returns (mismatches, skip_reason)."""
    slug = ch["slug"]
    pid = apple_podcast_id(ch)
    if not pid:
        return [], "no Apple podcast id in channels.json"

    site = load_site_titles(slug)
    if not site:
        return [], "no site feed/entries found"

    try:
        apple_eps = fetch_apple_episodes(pid)
    except urllib.error.HTTPError as e:
        return [], f"iTunes HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 - report and keep going on other channels
        return [], f"iTunes error: {e}"

    mismatches = []
    for ep in apple_eps:
        site_title = site.get(ep["guid"])
        if site_title is None:
            continue  # not on the site yet, or not joinable — skip
        if is_date_title(site_title):
            continue  # date-only placeholder title (scripts/date_titles.py): never flagged
        if norm_title(site_title) != norm_title(ep["title"]):
            mismatches.append({
                "platform": "apple",
                "slug": slug,
                "guid": ep["guid"],
                "site_title": site_title,
                "platform_title": ep["title"],
            })
    return mismatches, None


def spotify_show_id(ch: dict) -> str | None:
    if ch.get("spotify_show_id"):
        return str(ch["spotify_show_id"])
    url = (ch.get("platforms") or {}).get("spotify") or ""
    m = re.search(r"/show/([A-Za-z0-9]+)", url)
    return m.group(1) if m else None


def _spotify_request(req: urllib.request.Request, timeout: int = 30) -> dict:
    """urlopen + JSON, honouring 429 Retry-After. Raises urllib.error.HTTPError
    / URLError on failure; nothing sensitive is ever logged here."""
    for attempt in range(SPOTIFY_RETRIES + 1):
        try:
            with _urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == SPOTIFY_RETRIES:
                raise
            try:
                wait = int(e.headers.get("Retry-After", "5")) if e.headers else 5
            except ValueError:
                wait = 5
            if wait > SPOTIFY_MAX_RETRY_AFTER:
                raise
            print(f"  Spotify 429: waiting {wait}s (Retry-After) before retry")
            _sleep(wait + 1)
    raise RuntimeError("unreachable")


def spotify_token() -> str:
    """Client-credentials token. Raises SpotifyAuthError if rejected."""
    cid = os.environ.get("SPOTIFY_CLIENT_ID", "")
    secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "")
    basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    req = urllib.request.Request(
        SPOTIFY_TOKEN_URL,
        data=urllib.parse.urlencode({"grant_type": "client_credentials"}).encode(),
        headers={**UA, "Authorization": f"Basic {basic}",
                 "Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        data = _spotify_request(req)
    except urllib.error.HTTPError as e:
        if e.code in (400, 401, 403):
            reason = ""
            try:
                reason = json.loads(e.read().decode("utf-8", "replace")).get("error", "")
            except Exception:  # noqa: BLE001
                pass
            raise SpotifyAuthError(f"HTTP {e.code} {reason}".strip()) from None
        raise
    token = data.get("access_token")
    if not token:
        raise SpotifyAuthError("token response without access_token")
    return token


def fetch_spotify_episodes(show_id: str, token: str,
                           limit: int = SPOTIFY_MAX_EPISODES) -> list[dict]:
    """Return [{'title', 'release_date', 'duration_secs'}, ...] (recent first)."""
    url = (f"{SPOTIFY_API}/shows/{show_id}/episodes?"
           + urllib.parse.urlencode({"market": SPOTIFY_MARKET, "limit": "50"}))
    eps: list[dict] = []
    while url and len(eps) < limit:
        req = urllib.request.Request(url, headers={**UA, "Authorization": f"Bearer {token}"})
        data = _spotify_request(req)
        for it in data.get("items") or []:
            if not it:  # Spotify may return null items for unavailable episodes
                continue
            name = (it.get("name") or "").strip()
            date = (it.get("release_date") or "")[:10]
            if name and date:
                eps.append({"title": name, "release_date": date,
                            "duration_secs": (it.get("duration_ms") or 0) / 1000.0})
        url = data.get("next")
    return eps[:limit]


def load_site_entries(slug: str) -> list[dict]:
    """Full entries (video_id, title, published, duration_secs) for the join."""
    ej = FEEDS_DIR / f"{slug}.entries.json"
    if not ej.exists():
        return []
    return [e for e in json.loads(ej.read_text(encoding="utf-8"))
            if e.get("video_id") and (e.get("title") or "").strip() and e.get("published")]


def _pub_date(entry: dict):
    from datetime import date
    try:
        return date.fromisoformat(str(entry["published"])[:10])
    except ValueError:
        return None


def match_spotify_episode(sp: dict, entries: list[dict]) -> dict | None:
    """Join one Spotify episode to a site entry. Release date +-1 day, then:
    1. a candidate whose normalized title equals the Spotify title wins (so two
       episodes published the same day can never be cross-matched into a false
       mismatch);
    2. else the closest duration, tight tolerance max(2 s, 0.5 %) since Spotify
       ingests the very same audio file. None if no safe (or an ambiguous) join."""
    from datetime import date
    try:
        d = date.fromisoformat(sp["release_date"])
    except ValueError:
        return None
    near = []
    for e in entries:
        ed = _pub_date(e)
        if ed is not None and abs((ed - d).days) <= 1:
            near.append((abs((ed - d).days), e))
    target = norm_title(sp["title"])
    same = [e for _, e in near if norm_title(e["title"]) == target]
    if same:
        return same[0]
    cands = []
    for dd_days, e in near:
        dur = float(e.get("duration_secs") or 0)
        if not dur:
            continue
        diff = abs(dur - sp["duration_secs"])
        if diff > max(2.0, 0.005 * sp["duration_secs"]):
            continue
        cands.append((dd_days, diff, e))
    if not cands:
        return None
    cands.sort(key=lambda c: (c[0], c[1]))
    if len(cands) > 1 and cands[0][:2] == cands[1][:2]:
        return None  # ambiguous: never guess
    return cands[0][2]


def check_channel_spotify(ch: dict, token: str) -> tuple[list[dict], dict, str | None]:
    """Returns (mismatches, stats, warning). stats = {'compared', 'unjoined'}."""
    slug = ch["slug"]
    stats = {"compared": 0, "unjoined": 0}
    sid = spotify_show_id(ch)
    if not sid:
        return [], stats, "no Spotify show id in channels.json"
    entries = load_site_entries(slug)
    if not entries:
        return [], stats, "no site entries found"
    try:
        eps = fetch_spotify_episodes(sid, token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return [], stats, f"Spotify show {sid} not found (HTTP 404)"
        if e.code == 429:
            return [], stats, "Spotify HTTP 429 (rate limited, Retry-After too long or retries exhausted)"
        return [], stats, f"Spotify HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 - never print request details
        return [], stats, f"Spotify network error: {type(e).__name__}"
    if not eps:
        return [], stats, f"Spotify show {sid} returned no episodes"

    mismatches = []
    for sp in eps:
        e = match_spotify_episode(sp, entries)
        if e is None:
            stats["unjoined"] += 1
            continue
        if is_date_title(e["title"]):
            continue
        stats["compared"] += 1
        if norm_title(e["title"]) != norm_title(sp["title"]):
            mismatches.append({"platform": "spotify", "slug": slug, "guid": e["video_id"],
                               "site_title": e["title"], "platform_title": sp["title"]})
    return mismatches, stats, None


def spotify_configured() -> bool:
    return bool(os.environ.get("SPOTIFY_CLIENT_ID") and os.environ.get("SPOTIFY_CLIENT_SECRET"))


def main() -> int:
    if not CHANNELS_FILE.exists():
        print(f"ERROR: {CHANNELS_FILE} not found", file=sys.stderr)
        return 2

    channels = json.loads(CHANNELS_FILE.read_text(encoding="utf-8"))
    # "syndication": false -> we feed no platform; any link is the official show of
    # the rights holder, whose titles are not ours to compare.
    enabled = [c for c in channels if c.get("enabled") and c.get("syndication", True) is not False]

    all_mismatches: list[dict] = []
    skipped: list[str] = []
    checked = 0

    for ch in enabled:
        mm, skip = check_channel_apple(ch)
        if skip:
            skipped.append(f"{ch['slug']}: {skip}")
            continue
        checked += 1
        all_mismatches.extend(mm)
        # Be polite to the public iTunes endpoint.
        time.sleep(0.3)

    # --- Spotify ---
    sp_checked = 0
    sp_compared = 0
    sp_unjoined = 0
    sp_warnings: list[str] = []
    sp_enabled = spotify_configured()
    if not sp_enabled:
        print("NOTE: Spotify check skipped — set SPOTIFY_CLIENT_ID / "
              "SPOTIFY_CLIENT_SECRET to enable it (Apple is checked without a key).")
    else:
        try:
            token = spotify_token()
        except SpotifyAuthError as e:
            print(f"ERROR: Spotify rejected the credentials ({e}). Check the app at "
                  "https://developer.spotify.com/dashboard", file=sys.stderr)
            return 2
        except Exception as e:  # noqa: BLE001 - network: warn loudly, do not fake a pass
            token = None
            sp_warnings.append(f"token request failed ({type(e).__name__}); "
                               "Spotify not compared")
        if token:
            for ch in enabled:
                mm, st, warn = check_channel_spotify(ch, token)
                if warn:
                    sp_warnings.append(f"{ch['slug']}: {warn}")
                    continue
                sp_checked += 1
                sp_compared += st["compared"]
                sp_unjoined += st["unjoined"]
                all_mismatches.extend(mm)
                time.sleep(0.3)

    # --- report ---
    print(f"\nApple title check: {checked} channel(s) compared, "
          f"{len(skipped)} skipped, "
          f"{sum(1 for m in all_mismatches if m['platform'] == 'apple')} mismatch(es).")
    for s in skipped:
        print(f"  skipped {s}")
    if sp_enabled:
        print(f"Spotify title check: {sp_checked} channel(s) compared "
              f"({sp_compared} episode titles compared, {sp_unjoined} Spotify episodes "
              f"not joinable to a site episode), {len(sp_warnings)} warning(s), "
              f"{sum(1 for m in all_mismatches if m['platform'] == 'spotify')} mismatch(es).")
        for w in sp_warnings:
            print(f"WARNING Spotify {w}")
            print(f"::warning title=Spotify title check::{w}")

    lines = []
    for m in all_mismatches:
        plat = m["platform"]
        line = (f"[{m['slug']}] guid={m['guid']}\n"
                f"    site : {m['site_title']}\n"
                f"    {plat}: {m['platform_title']}")
        print(f"\nMISMATCH ({plat}) " + line)
        lines.append(f"- **{m['slug']}** ({plat}, `{m['guid']}`)\n"
                     f"  - site: `{m['site_title']}`\n"
                     f"  - {plat}: `{m['platform_title']}`")

    # GitHub Actions: expose result for the workflow (issue body / step summary).
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            if all_mismatches:
                f.write("ok=false\n")
                f.write("count=%d\n" % len(all_mismatches))
                f.write("details<<EOF\n" + "\n".join(lines) + "\nEOF\n")
            else:
                f.write("ok=true\n")
                f.write("count=0\n")

    gh_sum = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_sum:
        with open(gh_sum, "a", encoding="utf-8") as f:
            f.write("## Platform title verification\n\n")
            f.write(f"- Apple channels compared: **{checked}**\n")
            if sp_enabled:
                f.write(f"- Spotify channels compared: **{sp_checked}** "
                        f"({sp_compared} titles, {sp_unjoined} not joinable)\n")
                if sp_warnings:
                    f.write(f"- Spotify warnings (NOT compared): **{len(sp_warnings)}**\n")
                    for w in sp_warnings:
                        f.write(f"  - {w}\n")
            f.write(f"- Mismatches: **{len(all_mismatches)}**\n")
            if skipped:
                f.write(f"- Skipped: {len(skipped)}\n")
            if all_mismatches:
                f.write("\n### Stale titles (site vs platform)\n\n" + "\n".join(lines) + "\n")

    return 1 if all_mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
