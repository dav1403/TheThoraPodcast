"""
ci_ingest_watchdog.py
---------------------
Detects "green but empty" runs: the pipeline can finish successfully while
downloading nothing at all (per-episode errors are caught and logged, expired
YouTube cookies give silent 403s). A single zero run is normal (nothing new on
YouTube), so we only alert on a *streak* of zero runs while work is still
pending.

Mechanism
  - "Ingested this run" = same diff generate_summary.py uses: the growth of
    feeds/<slug>.entries.json versus /tmp/pre_run_counts.json written by
    ci_pre_run_counts.py at the start of the run. That is the ground truth
    (an episode only lands in entries.json once its audio is on R2).
  - "Pending work" = historical backlog still to fetch, from backfill_state.json:
    queued items (`todo`) plus, per channel, yt_video_count - episodes in feed
    (scripts/backlog.py — the same figure is shown on the private dashboard),
    PLUS the new videos whose download failed in this very run
    (scripts/new_failures.py): without them a total breakdown was invisible
    once the historical backlog was empty.
    When nothing is pending, a zero run means "nothing to do", not a failure:
    the streak goes back to 0, otherwise a streak past the threshold would keep
    alerting on "0 episode pending" until the next ingestion (issue #77).

State is persisted in feeds/ingest_state.json (committed by the workflow, which
already stages the whole feeds/ directory).

Outputs (GITHUB_OUTPUT, when running in Actions): added, pending, zero_streak.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import new_failures  # noqa: E402
from backlog import pending_backlog  # noqa: E402  (shared with the dashboard)

FEEDS_DIR = Path("feeds")
STATE_FILE = FEEDS_DIR / "ingest_state.json"
PRE_RUN_COUNTS = Path("/tmp/pre_run_counts.json")


def load_json(path: Path, default):
    try:
        text = Path(path).read_text(encoding="utf-8-sig").strip()
        return json.loads(text) if text else default
    except Exception:
        return default


def count_added() -> int:
    """Episodes newly written to the feeds during this run."""
    pre_run = load_json(PRE_RUN_COUNTS, {})
    if not pre_run:
        # No baseline (first run ever, or the pre-run step was skipped) — we
        # cannot measure a delta, so report 0 added but let the caller know via
        # the absence of pending data. Being conservative here is fine: the
        # streak only grows when work is pending.
        return 0
    total = 0
    for f in FEEDS_DIR.glob("*.entries.json"):
        slug = f.stem.replace(".entries", "")
        entries = load_json(f, [])
        now = len(entries) if isinstance(entries, list) else 0
        before = pre_run.get(slug, now)
        total += max(0, now - before)
    return total


def count_pending() -> int:
    """Episodes known to be missing from the feeds: historical backlog + new
    videos that failed to download in this run."""
    state = load_json(Path("backfill_state.json"), {})
    if not isinstance(state, dict):
        state = {}
    counts = {}
    for slug, ch in state.items():
        # entries.json is only needed for the yt_video_count term
        if isinstance(ch, dict) and isinstance(ch.get("yt_video_count"), int):
            entries = load_json(FEEDS_DIR / f"{slug}.entries.json", [])
            counts[slug] = len(entries) if isinstance(entries, list) else 0
    return pending_backlog(state, counts)["total"] + len(failed_new_videos(state))


def failed_new_videos(state: dict) -> set[str]:
    """New videos that failed in this run, minus those the backfill step got
    afterwards and those already counted in its queue."""
    failed = new_failures.recent(new_failures.load())
    if not failed:
        return failed
    for ch in state.values():
        if isinstance(ch, dict):
            failed -= set(ch.get("todo") or [])
    for f in FEEDS_DIR.glob("*.entries.json"):
        entries = load_json(f, [])
        if isinstance(entries, list):
            failed -= {e.get("video_id") for e in entries if isinstance(e, dict)}
    return failed


def main() -> None:
    FEEDS_DIR.mkdir(parents=True, exist_ok=True)
    added = count_added()
    pending = count_pending()

    state = load_json(STATE_FILE, {})
    if not isinstance(state, dict):
        state = {}
    streak = state.get("consecutive_zero_runs", 0)
    if not isinstance(streak, int) or streak < 0:
        streak = 0

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before = dict(state)
    if added > 0:
        streak = 0
        state["last_nonzero_run"] = now_iso
    elif pending > 0:
        streak += 1
    else:
        streak = 0  # nothing ingested but nothing pending either -> not a failure

    # The record is only rewritten when what the alerting reads moves (the
    # streak, an ingestion). `last_run` / `last_added` / `last_pending` describe
    # the last run that rewrote it. Rewriting it at every run - for a timestamp,
    # or for `last_added` going back to 0 the run after an ingestion - made
    # every idle run a new state generation, a full site redeploy and kept the
    # pipeline gate (scripts/pipeline_gate.py) from ever seeing an idle run.
    # Nothing reads these three fields (checked 22/11/2026).
    if streak != before.get("consecutive_zero_runs") or added > 0 or "last_run" not in before:
        state["consecutive_zero_runs"] = streak
        state["last_added"] = added
        state["last_pending"] = pending
        state["last_run"] = now_iso
        STATE_FILE.write_text(
            json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    print(f"Ingested this run: {added} | pending backlog: {pending} | "
          f"consecutive zero runs: {streak}")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"added={added}\n")
            fh.write(f"pending={pending}\n")
            fh.write(f"zero_streak={streak}\n")


if __name__ == "__main__":
    main()
