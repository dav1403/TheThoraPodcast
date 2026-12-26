"""
feeds_util.py
-------------
Shared helpers for the scripts that walk feeds/*.entries.json.

The site publishes one derived feed per guest speaker: generate_channel_pages.py
copies the matching episodes out of the host channels into
feeds/<speaker>.entries.json so the speakers are reachable the same way the
channels are. A plain feeds/*.entries.json glob therefore no longer means "one
file per channel".

Speaker feeds are duplicates of episodes that already live in a channel feed, so
per-episode work (AI tagging, R2 repair, duration lookups) must skip them: it
would be paid for twice, and anything written there is overwritten on the next
generator run. Use channel_entry_files() instead of globbing directly.
"""
import html
import json
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SPEAKERS_FILE = "speakers.json"


def plain_text(value: str | None) -> str:
    """Decode the HTML entities some stored titles / descriptions still carry.

    Old ingestions kept YouTube's `&#39;` / `&quot;` in entries.json, and every
    output escapes again, so visitors read the entity. Decode ONCE, at output
    time only, and always escape the result afterwards. File names, URLs and
    guids are still derived from the stored value: never feed this to
    slugify() / ep_path().
    """
    return html.unescape(value or "")


_MD_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((?:https?://|/)[^)\s]*\)")
_MD_LINE_RE = re.compile(r"^[ \t]*(?:#{1,6}|>)[ \t]+", re.MULTILINE)
_MD_BULLET_RE = re.compile(r"^([ \t]*)\*[ \t]+", re.MULTILINE)
_MD_UNDERSCORE_RE = re.compile(r"(?<![\w/])__(?=\S)(.+?)(?<=\S)__(?![\w/])")
_MD_STAR_RE = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])")


def strip_markdown(value: str | None) -> str:
    """Remove raw Markdown from a text shown as plain text (channel descriptions).

    The descriptions written by Claude (fetch_channel_info.py) can carry `**bold**`
    or headings. Output time only: the stored file is not modified. Unpaired `**`
    (truncated text) is dropped too; hashtags and URLs are left alone.
    """
    text = _MD_LINK_RE.sub(r"\1", value or "")
    text = _MD_LINE_RE.sub("", text)
    text = _MD_BULLET_RE.sub(r"\1• ", text)
    text = text.replace("**", "").replace("`", "")
    text = _MD_UNDERSCORE_RE.sub(r"\1", text)
    return _MD_STAR_RE.sub(r"\1", text)

# Podcasting 2.0 namespace, declared on <rss> so <podcast:guid> resolves.
PODCAST_NS = "https://podcastindex.org/namespace/1.0"

# Namespace UUID fixed by the <podcast:guid> spec. Do not change it: it is what
# makes the identifier reproducible across every tool that reads the feed.
PODCAST_GUID_NAMESPACE = uuid.UUID("ead4c236-bf58-58c6-a2c6-a6b28d128cb6")

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://")


def podcast_guid(feed_url: str) -> str:
    """The <podcast:guid> of a show, derived from its feed URL.

    The spec asks for a UUID v5 over the feed URL stripped of its protocol and
    of any trailing slash, so `https://example.com/feeds/x.xml` hashes as
    `example.com/feeds/x.xml`.

    This value must stay stable for the lifetime of a show: directories key
    their listing on it, so a GUID that moves creates the duplicate entry it
    exists to prevent. It is a pure function of the feed URL — never seed it
    from a random UUID, a hash of the episodes, or a YouTube channel id.
    """
    name = _SCHEME_RE.sub("", feed_url.strip()).rstrip("/")
    return str(uuid.uuid5(PODCAST_GUID_NAMESPACE, name))


# Extensions feedgen's podcast extension accepts for <itunes:image>. It tests
# the WHOLE string with a case-sensitive endswith(), query string included.
_ITUNES_IMAGE_EXTS = (".jpg", ".png")


def itunes_image_url(url: str | None) -> str | None:
    """An episode image URL that feedgen will accept for <itunes:image>, or None.

    feedgen's PodcastEntryExtension.itunes_image() raises
    ValueError("Image file must be png or jpg") unless the full URL ends with
    ".jpg" or ".png". YouTube appends a cache-busting query string to the
    thumbnail of a video whose thumbnail was replaced (e.g.
    ".../maxresdefault.jpg?v=7"), and that single URL used to abort the whole
    channel in build_rss_feed() — and with it the run's state push to R2.

    The query string and fragment are dropped when the path itself is a JPG/PNG
    (i.ytimg.com serves the same image without the cache buster). Anything else
    (WebP, AVIF, no extension) returns None: the episode then simply inherits
    the channel artwork, which is what directories fall back to anyway.
    """
    if not url or not url.strip():
        return None
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    if not parts.path.endswith(_ITUNES_IMAGE_EXTS):
        return None
    return urlunsplit(parts._replace(query="", fragment=""))


def speaker_slugs(root: Path = Path(".")) -> set[str]:
    """Slugs of the guest speakers whose feeds are derived from channel feeds."""
    try:
        speakers = json.loads((Path(root) / SPEAKERS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set()
    if not isinstance(speakers, list):
        return set()
    return {sp["slug"] for sp in speakers if isinstance(sp, dict) and sp.get("slug")}


def entries_slug(path: Path) -> str:
    """feeds/lev.entries.json -> 'lev'."""
    return Path(path).stem.replace(".entries", "")


def channel_entry_files(feeds_dir: Path, root: Path = Path(".")) -> list[Path]:
    """Sorted feeds/*.entries.json for real channels — derived speaker feeds excluded."""
    derived = speaker_slugs(root)
    return sorted(
        f for f in Path(feeds_dir).glob("*.entries.json")
        if entries_slug(f) not in derived
    )


# feedgen stamps <lastBuildDate> with the current time on every build. Every
# pipeline run rebuilds every channel feed, so an idle run used to rewrite the
# 25 feeds (~66 MB uploaded to R2, a new state generation, a full site
# redeploy). The date is now only moved when something else in the feed moved.
_LAST_BUILD_RE = re.compile(rb"<lastBuildDate>[^<]*</lastBuildDate>")


def write_feed_if_changed(feed_path: Path, xml: bytes) -> bool:
    """Write `xml` to `feed_path` unless the file already holds the same feed
    apart from <lastBuildDate> (then the file, its date included, is left
    untouched). Returns True when the file was written."""
    feed_path = Path(feed_path)
    if feed_path.is_file():
        old = feed_path.read_bytes()
        if _LAST_BUILD_RE.sub(b"", old) == _LAST_BUILD_RE.sub(b"", xml):
            return False
    feed_path.write_bytes(xml)
    return True
