"""Onboarding tracker: tell the person who added a channel when its whole
YouTube history is online.

Flow
  1. add_channel.yml opens a GitHub issue labelled ``onboarding`` per new
     channel (``open`` sub-command). The body carries machine-readable markers:
     ``<!-- onboarding-slug: <slug> -->`` and ``<!-- requested-by: <login> -->``.
  2. deploy-site.yml, build job: ``snapshot`` reads the state the site is built
     from (backfill_state.json + feeds/<slug>.entries.json) and prints, as a
     GITHUB_OUTPUT line, the channels whose history is complete.
  3. deploy-site.yml, verify job (after the live check passed, i.e. the content
     IS online): ``notify`` comments on each matching open issue, mentioning the
     requester (GitHub sends them an e-mail / mobile notification), and closes it.

"History complete" = backfill_rules.history_complete: the channel was scanned
(``last_scan`` set), its ``todo`` queue is empty and no download was given up
(``failed`` empty). RSS
channels have no backfill: complete as soon as their feed has episodes.

Only the standard library is used (runs before/without requirements.txt).
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backfill_rules import history_complete  # noqa: E402

LABEL = "onboarding"
SLUG_RE = re.compile(r"<!--\s*onboarding-slug:\s*([a-z0-9-]+)\s*-->", re.I)
REQ_RE = re.compile(r"<!--\s*requested-by:\s*([A-Za-z0-9-]+)\s*-->")
SITE_URL = "https://thetorahpodcast.net"


def _read_json(path, default):
    try:
        text = Path(path).read_text(encoding="utf-8-sig").strip()
        return json.loads(text) if text else default
    except (OSError, ValueError):
        return default


def complete_channels(root):
    """{slug: {"episodes": n, "youtube": m|None}} for channels whose history is online."""
    root = Path(root)
    channels = _read_json(root / "channels.json", [])
    state = _read_json(root / "backfill_state.json", {})
    processed = _read_json(root / "processed.json", {})
    done = {}
    for ch in channels:
        slug = ch.get("slug")
        if not slug or not ch.get("enabled", True):
            continue
        entries = _read_json(root / "feeds" / f"{slug}.entries.json", [])
        if not entries:
            continue
        if ch.get("source") == "rss":
            done[slug] = {"episodes": len(entries), "youtube": None}
            continue
        s = state.get(slug) or {}
        n_done = len(set(processed.get(slug) or []) | {e.get("video_id") for e in entries})
        if history_complete(s, n_done):
            done[slug] = {"episodes": len(entries), "youtube": s.get("yt_video_count")}
    return done


# ── GitHub API ────────────────────────────────────────────────────────────

def _gh(method, path, body=None):
    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GH_TOKEN"]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "ttp-onboarding-notify",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def open_issues():
    issues, page = [], 1
    while True:
        batch = _gh("GET", f"/issues?state=open&labels={LABEL}&per_page=100&page={page}")
        issues += [i for i in batch if "pull_request" not in i]
        if len(batch) < 100:
            return issues
        page += 1


def issue_slug(issue):
    m = SLUG_RE.search(issue.get("body") or "")
    return m.group(1).lower() if m else None


def notification_text(slug, info, requester):
    lines = []
    if requester:
        lines.append(f"@{requester}")
    lines.append(f"✅ L'historique complet de **{slug}** est en ligne : "
                 f"**{info['episodes']} épisodes**.")
    if info.get("youtube"):
        lines.append(f"(YouTube en compte {info['youtube']}, en incluant les vidéos "
                     "privées, supprimées ou ignorées.)")
    lines += [
        "",
        f"- Page : {SITE_URL}/{slug}.html",
        f"- Flux RSS : {SITE_URL}/feeds/{slug}.xml",
        "",
        "Les nouveaux épisodes continueront d'arriver automatiquement.",
    ]
    return "\n".join(lines)


# ── sub-commands ──────────────────────────────────────────────────────────

def cmd_open(args):
    for i in open_issues():
        if issue_slug(i) == args.slug:
            print(f"Onboarding issue already open for {args.slug}: #{i['number']}")
            return 0
    body = "\n".join([
        f"Suivi de l'intégration de **{args.author or args.slug}** (`{args.slug}`).",
        "",
        "Les 10 derniers épisodes sont importés tout de suite ; le reste de l'historique "
        "YouTube est rattrapé petit à petit par le backfill à chaque run du pipeline.",
        "",
        "Ce ticket sera **fermé automatiquement** avec un commentaire qui "
        + (f"mentionne @{args.requester} " if args.requester else "")
        + "dès que tout l'historique est en ligne sur le site.",
        "",
        f"<!-- onboarding-slug: {args.slug} -->",
        f"<!-- requested-by: {args.requester} -->" if args.requester else "",
    ]).strip()
    issue = _gh("POST", "/issues", {
        "title": f"Onboarding : {args.author or args.slug}",
        "body": body,
        "labels": [LABEL],
    })
    print(f"Opened onboarding issue #{issue['number']}: {issue['html_url']}")
    return 0


def cmd_snapshot(args):
    done = complete_channels(args.root)
    line = "complete=" + json.dumps(done, separators=(",", ":"), ensure_ascii=True)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    print(f"{len(done)} channel(s) with complete history")
    return 0


def cmd_notify(args):
    done = json.loads(args.complete or "{}")
    issues = open_issues()
    print(f"{len(issues)} open onboarding issue(s)")
    for i in issues:
        slug = issue_slug(i)
        if not slug:
            print(f"  #{i['number']}: no slug marker, skipped")
            continue
        if slug not in done:
            print(f"  #{i['number']} {slug}: history not complete yet")
            continue
        m = REQ_RE.search(i.get("body") or "")
        text = notification_text(slug, done[slug], m.group(1) if m else None)
        if args.dry_run:
            print(f"  #{i['number']} {slug}: WOULD comment + close:\n{text}")
            continue
        _gh("POST", f"/issues/{i['number']}/comments", {"body": text})
        _gh("PATCH", f"/issues/{i['number']}", {"state": "closed", "state_reason": "completed"})
        print(f"  #{i['number']} {slug}: notified and closed")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open", help="open the onboarding issue for a new channel")
    o.add_argument("--slug", required=True)
    o.add_argument("--author", default="")
    o.add_argument("--requester", default="")
    s = sub.add_parser("snapshot", help="print complete channels as a GITHUB_OUTPUT line")
    s.add_argument("--root", default=".")
    n = sub.add_parser("notify", help="comment + close issues of complete channels")
    n.add_argument("--complete", default="{}", help="JSON from `snapshot`")
    n.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    try:
        return {"open": cmd_open, "snapshot": cmd_snapshot, "notify": cmd_notify}[args.cmd](args)
    except urllib.error.HTTPError as e:
        print(f"GitHub API error {e.code}: {e.read()[:300]!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
