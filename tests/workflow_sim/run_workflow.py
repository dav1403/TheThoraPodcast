"""Runs the REAL steps of .github/workflows/repair_missing_audio.yml offline.

The text of each `run:`, its `if:` and its `env:` are read from the workflow
file and executed in order by bash, as GitHub would, against a local fake S3
(moto) and a fake YouTube (fakes/sitecustomize.py). Fictional channels, no
secret, no network, no notification. Linux only (/tmp, symlinks).

Not run, listed at the end: `uses:` actions, system installs, steps outside the
import (pages, artwork, themes, transcripts, search index) and every step that
writes to GitHub (issues, deployments).

usage: python tests/workflow_sim/run_workflow.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import boto3
import yaml
from moto.server import ThreadedMotoServer

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((REPO / ".github/workflows/repair_missing_audio.yml").read_text(encoding="utf-8"))
JOB = WORKFLOW["jobs"]["update"]
SKIP = re.compile(r"^(Widen|Install |Generate|Build|Tag |Fetch|Alert|Deploy|Write YouTube cookies|Snapshot retention)")
BUCKET = "simulation"
SLUGS = [f"chaine-{c}" for c in "abcdefghijkl"]


class S(dict):
    __getattr__ = lambda self, k: self.get(k, "")


def expr(text: str, ctx: dict, status: str):
    """Subset of the GitHub expression language used by this workflow."""
    code = text.strip().replace("&&", " and ").replace("||", " or ")
    code = re.sub(r"!(?!=)", " not ", code)
    code = re.sub(r"\b(steps|github|env|secrets|runner|inputs)((?:\.[A-Za-z0-9_-]+)+)",
                  lambda m: "get(" + repr(m[1] + m[2]) + ")", code)

    def get(path):
        cur = ctx
        for part in path.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
            if cur is None:
                return ""
        return cur
    return eval(code, {"__builtins__": {}}, {  # noqa: S307 - our own workflow file
        "get": get, "always": lambda: True, "success": lambda: status == "success",
        "failure": lambda: status == "failure", "cancelled": lambda: False,
        "true": True, "false": False, "hashFiles": lambda *a: ""})


def fill(value, ctx, status="success") -> str:
    def one(m):
        out = expr(m[1], ctx, status)
        return str(out).lower() if isinstance(out, bool) else str(out)
    return re.sub(r"\$\{\{(.*?)\}\}", one, str(value))


def read_env(path: Path) -> dict:
    """What a step left in $GITHUB_ENV for the next ones (the lease token)."""
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line) if path.exists() else {}


class Sim:
    def __init__(self, tmp: Path, endpoint: str):
        self.tmp, self.endpoint = tmp, endpoint
        self.s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id="x", aws_secret_access_key="x",
                               region_name="us-east-1")
        self.s3.create_bucket(Bucket=BUCKET)
        self.channels = [{"slug": s, "youtube_channel_id": "UC" + s, "podcast_author": s,
                          "podcast_email": "test@example.invalid", "enabled": True} for s in SLUGS]
        self.world = {"now": datetime.now(timezone.utc).isoformat(), "broken_channels": [],
                      "videos": [{"id": f"old-{s}", "channel": "UC" + s, "age_h": 24 * 300} for s in SLUGS]}
        self.n = 0
        self.seed()

    def video(self, vid, slug, **kw):
        self.world["videos"] = [v for v in self.world["videos"] if v["id"] != vid]
        self.world["videos"].append({"id": vid, "channel": "UC" + slug, **kw})

    def env(self, work: Path) -> dict:
        (self.tmp / "world.json").write_text(json.dumps(self.world), encoding="utf-8")
        return {"PATH": os.environ["PATH"], "HOME": str(self.tmp), "LANG": "C.UTF-8",
                "PYTHONPATH": str(Path(__file__).parent / "fakes"), "PYTHONDONTWRITEBYTECODE": "1",
                "SIM_WORLD": str(self.tmp / "world.json"), "SIM_LOG": str(self.tmp / "downloads.log"),
                "RUNNER_TEMP": str(work.parent / "runner"), "GITHUB_RUN_ID": str(1000 + self.n)}

    def checkout(self) -> Path:
        """A fresh runner: source only, one commit whose id depends only on the source."""
        self.n += 1
        work = self.tmp / f"run{self.n}" / "repo"
        shutil.copytree(REPO / "scripts", work / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (work.parent / "runner").mkdir()
        (work / "channels.json").write_text(json.dumps(self.channels), encoding="utf-8")
        (work / "speakers.json").write_text("[]", encoding="utf-8")
        fixed = {**os.environ, **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in
                 (("NAME", "sim"), ("EMAIL", "sim@example.invalid"), ("DATE", "2026-01-01T00:00:00Z"))}}
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "source"]):
            subprocess.run(["git", *cmd], cwd=work, env=fixed, check=True)
        for f in Path("/tmp").glob("*"):  # a new runner has an empty /tmp for these files
            if f.name in ("auth_error", "channel_errors.jsonl", "ingest_events.jsonl", "backfill_budget", "pre_run_counts.json"):
                f.unlink()
        return work

    def seed(self):
        work = self.checkout()
        (work / "feeds").mkdir()
        for s in SLUGS:
            (work / f"feeds/{s}.entries.json").write_text(json.dumps([{
                "video_id": "old-" + s, "title": "Cours fictif old-" + s, "description": "", "published": "2026-01-02T00:00:00Z",
                "audio_url": "https://audio.invalid/x.mp3", "file_size": 1, "duration_secs": 60, "thumbnail": ""}]), encoding="utf-8")
            (work / f"feeds/{s}.xml").write_text("<rss/>", encoding="utf-8")
        (work / "processed.json").write_text("{}", encoding="utf-8")
        env = {**self.env(work), **self.job_env({"github": {"ref": "refs/heads/simulation"}})}
        env["GITHUB_ENV"] = str(work.parent / "runner" / "env")
        for cmd in ("lock acquire --ttl-minutes 5 --wait-minutes 0", "push --root . --init", "lock release"):
            subprocess.run([sys.executable, "scripts/site_state.py", *cmd.split()], cwd=work, check=True,
                           env={**os.environ, **env, **read_env(Path(env["GITHUB_ENV"]))}, stdout=subprocess.DEVNULL)

    def secrets(self) -> dict:
        return {"R2_ENDPOINT_URL": self.endpoint, "R2_ACCESS_KEY_ID": "x", "R2_SECRET_ACCESS_KEY": "x", "R2_BUCKET_NAME": BUCKET,
                "R2_PUBLIC_URL": "https://audio.invalid", "YOUTUBE_API_KEY": "fictive", "GITHUB_TOKEN": "fictive"}

    def job_env(self, ctx) -> dict:
        ctx = {**ctx, "secrets": self.secrets()}
        return {k: fill(v, ctx) for k, v in WORKFLOW["env"].items()}

    def run(self, event="schedule", inputs=None, before=None) -> S:
        work = self.checkout()
        runner = work.parent / "runner"
        log = self.tmp / "downloads.log"
        log.unlink(missing_ok=True)
        ctx = {"steps": {}, "secrets": self.secrets(), "runner": {"temp": str(runner)},
               "github": {"event_name": event, "ref": "refs/heads/simulation", "ref_name": "simulation", "repository": "sim/sim",
                          "run_id": str(1000 + self.n), "run_number": str(self.n), "server_url": "https://example.invalid",
                          "actor": "sim", "event": {"inputs": inputs or {}}}}
        env = {**self.env(work), "GITHUB_EVENT_NAME": event, "GITHUB_SHA": "0", **self.job_env(ctx)}
        assert env["TTP_STATE_PREFIX"] == "_state-staging/", "the simulation must never use the production prefix"
        status, executed, skipped, text = "success", [], [], {}
        for step in JOB["steps"]:
            name = step.get("name") or step.get("uses", "?")
            if "run" not in step or SKIP.match(name):
                skipped.append(name)
                continue
            ctx["env"] = env
            cond = str(step.get("if", "success()")).replace("${{", "").replace("}}", "")
            wanted = bool(expr(cond, ctx, status))
            if "always()" not in cond and status != "success":
                wanted = False
            rec = ctx["steps"].setdefault(step.get("id", name), {"outputs": {}, "outcome": "skipped"})
            if not wanted:
                continue
            for hook, action in (before or {}).items():
                if name.startswith(hook):
                    action(work)
            out = runner / "output"
            out.write_text("")
            step_env = {**env, **{k: fill(v, ctx, status) for k, v in (step.get("env") or {}).items()},
                        "GITHUB_OUTPUT": str(out), "GITHUB_ENV": str(runner / "env"), "GITHUB_STEP_SUMMARY": str(runner / "summary")}
            p = subprocess.run(["bash", "-e", "-c", fill(step["run"], ctx, status)], cwd=work, env=step_env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
            env.update(read_env(runner / "env"))
            executed.append(name)
            text[name] = p.stdout
            rec["outputs"] = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
            rec["outcome"] = "success" if p.returncode == 0 else "failure"
            if p.returncode and not step.get("continue-on-error"):
                status = "failure"
        self.last = text
        return S(status=status, executed=executed, skipped=skipped, steps=ctx["steps"], text=text,
                 attempts=log.read_text().split() if log.exists() else [], health=self.obj("_state-staging-health.json"),
                 lock=self.obj("_state-staging/_lock.json"), gate=self.obj("_state-staging/_gate.json"),
                 backfill=self.obj("_state-staging/backfill_state.json") or {})

    def obj(self, key):
        try:
            return json.loads(self.s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
        except self.s3.exceptions.NoSuchKey:
            return None

    def entries(self, slug):
        return [e["video_id"] for e in self.obj(f"_state-staging/feeds/{slug}.entries.json")]


CHECKS: list[tuple[str, bool, str]] = []


def check(label, ok, detail=""):
    CHECKS.append((label, bool(ok), str(detail)))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else f"   [{detail}]"), flush=True)


def scenarios(sim: Sim):
    a, b, c, d, e = SLUGS[:5]
    sim.video("new1", a, age_h=2)
    sim.video("prem", b, state="upcoming", duration="P0D", live={"scheduledStartTime": -30})
    sim.video("ended", c, age_h=3, error="This live stream recording is not available.")
    sim.video("hist", d, age_h=24 * 200)
    r = sim.run()
    check("nominal run is green", r.status == "success", {k: v["outcome"] for k, v in r.steps.items()})
    check("new and old courses imported", "new1" in sim.entries(a) and "hist" in sim.entries(d), r.attempts)
    check("premiere and unfinished recording not imported", "prem" not in sim.entries(b) and "ended" not in sim.entries(c))
    check("premiere deferred with a date", "prem" in (r.backfill.get(b, {}).get("deferred") or {}), r.backfill.get(b))
    check("health record written with the real state module", (r.health or {}).get("run", {}).get("published") is True, r.health)
    check("state lease released", not r.lock or r.lock.get("released") or r.steps["Release the state lease"]["outcome"] == "success", r.lock)

    r = sim.run()
    imported = [v for v in r.attempts if v != "ended"]
    check("second run imports nothing twice", imported == [] and sim.entries(a).count("new1") == 1, r.attempts)
    r = sim.run()
    r2 = sim.run("workflow_dispatch", {"scheduled": "true"})
    gate = r2.steps["gate"]["outputs"]
    check("gate: a recording still awaited keeps the full run (prudent, retried)", gate.get("run") == "true" and "ended" in gate["reason"], gate)
    sim.video("ended", c, age_h=3)
    r = sim.run()
    check("recording now available: imported once", sim.entries(c).count("ended") == 1, r.attempts)
    sim.run()
    r2 = sim.run("workflow_dispatch", {"scheduled": "true"})
    gate = r2.steps["gate"]["outputs"]
    check("gate: a start by the Cloudflare scheduler can stop early", gate.get("run") == "false", gate)
    check("gate stopped: nothing else runs", len(r2.executed) <= 3 and r2.status == "success", r2.executed)
    r = sim.run("workflow_dispatch", {"scheduled": "false", "process_budget": "0", "backfill_budget_override": "0"})
    check("manual start: full run, budgets 0 respected", r.steps["gate"]["outputs"].get("run") == "true" and r.attempts == [], r.attempts)

    sim.video("new2", a, age_h=1)
    sim.world["broken_channels"] = ["UC" + e]
    r = sim.run()
    check("one broken channel: red run", r.status == "failure")
    check("one broken channel: the others are published", "new2" in sim.entries(a) and r.steps["push"]["outcome"] == "success")
    check("one broken channel: named in the health record", r.health["channels"][e]["status"] == "channel_error" and r.health["run"]["published"], r.health["channels"][e])
    sim.world["broken_channels"] = []

    sim.video("new3", a, age_h=1)
    sim.video("new4", b, age_h=1)
    sim.channels[0]["ingest"] = False
    r = sim.run()
    check("ingest false: green run, channel not imported", r.status == "success" and "new3" not in sim.entries(a), r.status)
    check("ingest false: other channels imported, episodes kept", "new4" in sim.entries(b) and {"new1", "new2"} <= set(sim.entries(a)))
    check("ingest false: status in the record", r.health["channels"][a]["status"] == "suspended")
    sim.channels[0]["ingest"] = "false"
    gen = sim.obj("_state-staging/_manifest.json")["generation"]
    r = sim.run()
    check("ingest in quotes: run stopped, nothing published", r.status == "failure" and sim.obj("_state-staging/_manifest.json")["generation"] == gen
          and r.attempts == [])
    del sim.channels[0]["ingest"]
    r = sim.run()
    check("ingest removed: the period is imported", "new3" in sim.entries(a), r.attempts)

    sim.video("new5", a, age_h=1)
    gen = sim.obj("_state-staging/_manifest.json")["generation"]
    r = sim.run(before={"Push the new state": lambda w: (w / f"feeds/{d}.entries.json").write_text("[]")})
    check("push refused by the anti-loss guard: red, nothing published", r.status == "failure" and r.steps["push"]["outcome"] == "failure"
          and sim.obj("_state-staging/_manifest.json")["generation"] == gen)
    check("push refused: recorded as interrupted, lease released", r.health["scope"] == "publication_interrupted"
          and r.steps["Release the state lease"]["outcome"] == "success", r.health["scope"])
    r = sim.run()
    check("next run recovers without a duplicate", r.status == "success" and sim.entries(a).count("new5") == 1, r.status)
    sim.world["videos"][-1:] = []
    keys = [o["Key"] for o in sim.s3.list_objects_v2(Bucket=BUCKET)["Contents"]]
    check("nothing written under the production prefix", not [k for k in keys if k.startswith("_state/") or k == "_state-health.json"])
    return r


def main() -> int:
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=0)
    server.start()
    host, port = server.get_host_and_port()
    with tempfile.TemporaryDirectory(prefix="ttp-sim-") as tmp:
        sim = Sim(Path(tmp), f"http://{host}:{port}")
        try:
            r = scenarios(sim)
            print("\nSteps run: " + "; ".join(r.executed) + "\nSteps not run: " + "; ".join(r.skipped))
        finally:
            if any(not ok for _, ok, _ in CHECKS) or not CHECKS or sys.exc_info()[0]:
                for name, out in getattr(sim, "last", {}).items():
                    print(f"\n--- {name}\n{out[-1500:]}")
            server.stop()
    bad = [x for x in CHECKS if not x[1]]
    print(f"\n{len(CHECKS) - len(bad)}/{len(CHECKS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
