"""
page_names.py
-------------
File name (hence URL) of every episode page. Stdlib only, shared by the
generator, the RSS writer, the ingestion scripts and title_resync.py.
js/utils.js::epUrl() mirrors ep_path() for the pages that read the feeds.

An episode page is named after its title and its day. Several classes of one
rav can share both ("Daf Yomi" morning and evening, a series uploaded in one
go, two long titles cut at the same 70 characters): they used to overwrite each
other, and all but one had no page of their own.

Rule: the class that already owns the shared address keeps it, every other one
gets the same name with its video id appended. The exception is STORED in the
entry, never re-derived, so that an address handed out once cannot move when a
class is added, removed, reordered or renamed around it:

    "page_files": {"<page directory>": "<file>.html"}

It is keyed by directory because a class of a guest speaker has two pages: one
under the host channel, one under the guest. An entry without `page_files` uses
the plain name.

Who writes it:
  - claim_page():   at ingestion / rename, for ONE entry joining the others;
  - assign_pages(): for the classes that already collided before this module
                    existed. The page online is the last one written, i.e. the
                    LAST of the list: that one keeps the address.
"""
import hashlib
import re
import unicodedata


def slugify(title: str, max_len: int = 70) -> str:
    nfd = unicodedata.normalize("NFD", title)
    result = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    result = result.lower()
    result = re.sub(r"[^a-z0-9א-תװ-״]+", "-", result)
    result = result.strip("-")
    result = re.sub(r"-+", "-", result)
    return result[:max_len].rstrip("-")


def plain_filename(ep: dict, ch_slug: str = "") -> str:
    """The name derived from the title and the day only (may be shared)."""
    slug = slugify(ep.get("title", "")) or ep.get("video_id", "episode")
    if ch_slug:
        prefix = ch_slug + "-"
        if slug.startswith(prefix):
            slug = slug[len(prefix):] or ep.get("video_id", "episode")
    return f"{slug}-{ep['published'][:10]}.html"


def ep_filename(ep: dict, ch_slug: str = "") -> str:
    return (ep.get("page_files") or {}).get(ch_slug) or plain_filename(ep, ch_slug)


def ep_path(ch_slug: str, ep: dict) -> str:
    return f"{ch_slug}/{ep_filename(ep, ch_slug)}"


def _own_filename(ep: dict, ch_slug: str) -> str:
    """The plain name + the video id. The guid of an external RSS feed can be
    anything (a URL...): it is hashed unless it is already safe in a file name."""
    vid = str(ep.get("video_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", vid):
        vid = hashlib.sha1((vid or str(ep.get("audio_url"))).encode("utf-8")).hexdigest()[:12]
    return f"{plain_filename(ep, ch_slug)[:-len('.html')]}-{vid}.html"


def _has_page(ep: dict) -> bool:
    return bool(ep.get("title") and ep.get("published"))


def _set_own(ep: dict, ch_slug: str) -> None:
    ep["page_files"] = {**(ep.get("page_files") or {}), ch_slug: _own_filename(ep, ch_slug)}


def assign_pages(ch_slug: str, entries: list[dict]) -> int:
    """Give a page of its own to every entry that shares a plain name without
    having been told apart yet. In place, idempotent; returns the number of
    entries changed."""
    owners: dict[str, dict] = {}
    changed = 0
    for ep in entries:
        if not _has_page(ep) or ch_slug in (ep.get("page_files") or {}):
            continue
        name = plain_filename(ep, ch_slug)
        previous = owners.get(name)
        if previous is not None:
            _set_own(previous, ch_slug)
            changed += 1
        owners[name] = ep
    return changed


def claim_page(ep: dict, entries: list[dict], ch_slug: str) -> None:
    """Name the page of `ep`, which is joining `entries` or has just been
    renamed. It never takes an address used by another class, nor one that
    redirects to another class (`page_aliases`)."""
    ep.pop("page_files", None)
    if not _has_page(ep):
        return
    name = plain_filename(ep, ch_slug)
    for other in entries:
        if other is ep or not _has_page(other):
            continue
        if name == ep_filename(other, ch_slug) or name in (other.get("page_aliases") or []):
            _set_own(ep, ch_slug)
            return
