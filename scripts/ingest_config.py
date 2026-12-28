"""The per-channel import switch of channels.json: `"ingest": false`.

`"ingest": false` stops bringing NEW content into TTP for one channel, and does
only that. The channel, its pages, its feed, its audio and its past episodes stay
as they are. Without the field (or with `true`) nothing changes.

It is independent from the other settings:
  enabled      false = the channel leaves the site, the app and the pipeline
  syndication  false = the feed asks the platforms not to list the show
  ingest       false = no new episode, no history import, no external feed sync,
               no first import of an empty channel, no title re-reading

Still done for a suspended channel: its RSS file is written again from the
episodes already there (so a change of settings reaches it), its pages are
generated, its existing episodes keep being tagged and transcribed.

Coming back is removing the field: the channel is read again at the next run,
and what was published meanwhile is imported (new-episode step for the 100
latest videos, history scan for the rest). To leave that period out, the ids
must be put in processed.json first (see docs/import-et-surveillance.md).

Three steps of the workflow read channels.json themselves (external feeds, first
import, titles). `run` executes them as they are when nothing is suspended;
otherwise from a temporary view of the repository where channels.json has no
suspended channel. The real file is never modified.

CLI:  check                          validates the field, lists suspended channels
      filter --out F                 writes the list of importable channels
      run -- python scripts/x.py     runs a step on the importable channels
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CHANNELS_FILE = "channels.json"
SCRATCH_DIRS = ("tmp_audio", "__pycache__")  # losing them with the view is fine


def ingest_enabled(channel: dict) -> bool:
    """False only for `"ingest": false`. Anything but a boolean is refused: a
    `"false"` in quotes silently read as true would import against the decision."""
    value = channel.get("ingest", True)
    if not isinstance(value, bool):
        raise ValueError(f"{channel.get('slug')}: \"ingest\" must be true or false, not {value!r}")
    return value


def importable(channels: list[dict]) -> list[dict]:
    return [c for c in channels if ingest_enabled(c)]


def suspended_slugs(channels: list[dict]) -> list[str]:
    return [c["slug"] for c in channels if not ingest_enabled(c)]


def load(path: str | os.PathLike = CHANNELS_FILE) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def build_view(root: Path, view: Path, channels: list[dict]) -> None:
    """`view` = links to everything in `root`, except channels.json (filtered).
    What a step writes in feeds/, artwork/ or processed.json goes to `root`."""
    for item in root.iterdir():
        if item.name not in (CHANNELS_FILE, ".git"):
            (view / item.name).symlink_to(item.resolve(), target_is_directory=item.is_dir())
    (view / CHANNELS_FILE).write_text(json.dumps(channels, ensure_ascii=False, indent=2), encoding="utf-8")


def run(command: list[str], root: Path = Path(".")) -> int:
    root = root.resolve()
    channels = load(root / CHANNELS_FILE)
    suspended = suspended_slugs(channels)
    if not suspended:
        return subprocess.run(command, cwd=root).returncode
    print(f"Import suspended for: {', '.join(suspended)}", flush=True)
    with tempfile.TemporaryDirectory(prefix="ttp-ingest-") as tmp:
        view = Path(tmp)
        build_view(root, view, importable(channels))
        code = subprocess.run(command, cwd=view).returncode
        # A file created at the top of the view would be lost with it: say so.
        for item in view.iterdir():
            lost_dir = item.is_dir() and item.name not in SCRATCH_DIRS and any(item.iterdir())
            if not item.is_symlink() and (item.is_file() or lost_dir) and item.name != CHANNELS_FILE:
                print(f"::error::{item.name} was written outside the repository by {command[-1]}")
                code = code or 1
        return code


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:2] == ["run", "--"] and argv[2:]:
        return run(argv[2:])
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("check", "filter"):
        s = sub.add_parser(name)
        s.add_argument("--channels", default=CHANNELS_FILE)
        if name == "filter":
            s.add_argument("--out", required=True)
    args = p.parse_args(argv)
    try:
        channels = load(args.channels)
        suspended = suspended_slugs(channels)
    except (ValueError, OSError) as exc:
        print(f"::error::import settings: {exc}")
        return 1
    if args.cmd == "filter":
        Path(args.out).write_text(json.dumps(importable(channels), ensure_ascii=False), encoding="utf-8")
    print("Import suspended for: " + (", ".join(suspended) or "no channel"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
