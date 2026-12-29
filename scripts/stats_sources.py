"""Espace rav — data sources (network). Each one is optional.

A source is ACTIVE as soon as its secret exists; otherwise it reports itself
inactive and the pipeline goes on with the others (never a silent zero: the
workflow summary lists which sources ran).

  * Cloudflare R2 downloads — GraphQL Analytics dataset
    `r2OperationsAdaptiveGroups` (GetObject requests per object, hour and region),
    turned into listening sessions by stats_core.downloads_from_hourly
    (robots and Range requests filtered out).
    Needs CF_API_TOKEN (permission "Account Analytics: Read"). The account id
    is taken from CF_ACCOUNT_ID or, failing that, from the host of
    R2_ENDPOINT_URL (<account>.r2.cloudflarestorage.com). Retention on
    Cloudflare's side is ~31 days: the daily job archives into the history.
  * GA4 site plays — Data API (runReport) on the property of the site tag
    G-7Z2QEN865Y. Needs GA4_SA_JSON (service account key with Viewer access
    on the property). GA4_PROPERTY_ID is optional: without it the property
    is discovered through the Admin API (data stream measurement id).

Nothing sensitive is printed: only row / day counts.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import stats_core as core

CF_GRAPHQL = "https://api.cloudflare.com/client/v4/graphql"
GA4_MEASUREMENT_ID = "G-7Z2QEN865Y"
GA_DATA = "https://analyticsdata.googleapis.com/v1beta"
GA_ADMIN = "https://analyticsadmin.googleapis.com/v1beta"


class SourceUnavailable(Exception):
    """The source is not configured (missing secret) — not an error."""


# --------------------------------------------------------------------------
# Cloudflare R2
# --------------------------------------------------------------------------

def cf_account_id() -> str:
    acc = (os.environ.get("CF_ACCOUNT_ID") or "").strip()
    if acc:
        return acc
    host = urlsplit((os.environ.get("R2_ENDPOINT_URL") or "").strip()).netloc
    if host.endswith(".r2.cloudflarestorage.com"):
        return host.split(".", 1)[0]
    raise SourceUnavailable("CF_ACCOUNT_ID absent and not derivable from R2_ENDPOINT_URL")


R2_HOURLY_QUERY = """
query R2Hourly($account: string!, $start: Time!, $end: Time!, $bucket: string!, $limit: uint64!) {
  viewer {
    accounts(filter: {accountTag: $account}) {
      r2OperationsAdaptiveGroups(
        limit: $limit
        filter: {datetime_geq: $start, datetime_lt: $end, bucketName: $bucket, actionType: "GetObject",
                 objectName_like: "%.mp3"}
      ) {
        sum { requests }
        dimensions { objectName datetimeHour eyeballRegion }
      }
    }
  }
}
"""
R2_LIMIT = 10000


def parse_r2_hourly(payload: dict) -> list[tuple[str, str, str, int]]:
    """GraphQL response -> [(video_id, hour, region, requests)] (non-MP3 objects ignored)."""
    if payload.get("errors"):
        msgs = "; ".join(str(e.get("message")) for e in payload["errors"])
        raise RuntimeError(f"Cloudflare GraphQL error: {msgs}")
    accounts = (((payload.get("data") or {}).get("viewer") or {}).get("accounts") or [])
    out = []
    for acc in accounts:
        for g in acc.get("r2OperationsAdaptiveGroups") or []:
            dims = g.get("dimensions") or {}
            vid = core.video_id_from_object(dims.get("objectName") or "")
            n = int(((g.get("sum") or {}).get("requests")) or 0)
            if vid and n > 0:
                out.append((vid, str(dims.get("datetimeHour") or ""), str(dims.get("eyeballRegion") or ""), n))
    return out


def fetch_r2_downloads(days: list[date], session=None) -> dict[str, dict[str, int]]:
    token = (os.environ.get("CF_API_TOKEN") or "").strip()
    if not token:
        raise SourceUnavailable("CF_API_TOKEN absent")
    bucket = (os.environ.get("R2_BUCKET_NAME") or "").strip()
    if not bucket:
        raise SourceUnavailable("R2_BUCKET_NAME absent")
    account = cf_account_id()
    import requests
    s = session or requests.Session()

    def window(start: datetime, end: datetime) -> list[tuple[str, str, str, int]]:
        """Rows of [start, end); a window that hits the row limit is split in two."""
        r = s.post(CF_GRAPHQL, timeout=60,
                   headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                   json={"query": R2_HOURLY_QUERY,
                         "variables": {"account": account, "bucket": bucket, "limit": R2_LIMIT,
                                       "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                       "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}})
        if r.status_code in (401, 403):
            raise RuntimeError(f"Cloudflare API refused the token (HTTP {r.status_code}): "
                               "it needs the 'Account Analytics: Read' permission")
        r.raise_for_status()
        rows = parse_r2_hourly(r.json())
        raw = len(((((r.json().get("data") or {}).get("viewer") or {}).get("accounts") or [{}])[0]
                   .get("r2OperationsAdaptiveGroups") or []))
        if raw >= R2_LIMIT:
            if end - start <= timedelta(hours=1):
                raise RuntimeError(f"Cloudflare R2: more than {R2_LIMIT} rows in one hour ({start})")
            mid = start + (end - start) / 2
            mid = mid.replace(minute=0, second=0, microsecond=0)
            if mid <= start:
                mid = start + timedelta(hours=1)
            return window(start, mid) + window(mid, end)
        return rows

    out = {}
    for d in days:
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        cells: dict[tuple[str, str, str], int] = {}
        for vid, hour, region, n in window(start, start + timedelta(days=1)):
            cells[(vid, hour, region)] = cells.get((vid, hour, region), 0) + n
        out[d.isoformat()] = core.downloads_from_hourly(cells)
    return out


# --------------------------------------------------------------------------
# GA4
# --------------------------------------------------------------------------

def _ga_session():
    raw = (os.environ.get("GA4_SA_JSON") or "").strip()
    if not raw:
        raise SourceUnavailable("GA4_SA_JSON absent")
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    creds = service_account.Credentials.from_service_account_info(
        json.loads(raw), scopes=["https://www.googleapis.com/auth/analytics.readonly"])
    return AuthorizedSession(creds)


def ga4_property(session) -> str:
    pid = (os.environ.get("GA4_PROPERTY_ID") or "").strip()
    if pid:
        return pid if pid.startswith("properties/") else f"properties/{pid}"
    r = session.get(f"{GA_ADMIN}/accountSummaries", params={"pageSize": 200}, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"GA4 Admin API HTTP {r.status_code}: set GA4_PROPERTY_ID or enable "
                           "the Google Analytics Admin API on the service account's project")
    props = [p["property"] for a in r.json().get("accountSummaries", [])
             for p in a.get("propertySummaries", [])]
    for prop in props:
        rs = session.get(f"{GA_ADMIN}/{prop}/dataStreams", timeout=60)
        if rs.status_code >= 400:
            continue
        for st in rs.json().get("dataStreams", []):
            if (st.get("webStreamData") or {}).get("measurementId") == GA4_MEASUREMENT_ID:
                return prop
    raise RuntimeError(f"no GA4 property visible to the service account carries {GA4_MEASUREMENT_ID} "
                       f"({len(props)} properties visible)")


def _run_report(session, prop: str, start: date, end: date, dims: list[str]) -> list[dict]:
    body = {
        "dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
        "dimensions": [{"name": d} for d in dims],
        "metrics": [{"name": "eventCount"}],
        "dimensionFilter": {"filter": {"fieldName": "eventName",
                                       "inListFilter": {"values": list(core.GA4_EVENTS)}}},
        "limit": 100000,
    }
    r = session.post(f"{GA_DATA}/{prop}:runReport", json=body, timeout=120)
    if r.status_code >= 400:
        raise RuntimeError(f"GA4 runReport HTTP {r.status_code}: {r.text[:300]}")
    return r.json().get("rows") or []


def _ga_day(v: str) -> str:
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}"


def parse_ga_page_rows(rows: list[dict]) -> dict[str, dict[str, int]]:
    """rows of (date, eventName, pagePath) -> {day: {'event|url_slug': n}}."""
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        d, ev, path = [x.get("value", "") for x in row["dimensionValues"]]
        page = core.page_slug(path)
        if not page:
            continue
        n = int(row["metricValues"][0]["value"])
        day = out.setdefault(_ga_day(d), {})
        key = f"{ev}|{page}"
        day[key] = day.get(key, 0) + n
    return out


def parse_ga_ep_rows(rows: list[dict]) -> dict[str, dict[str, int]]:
    """rows of (date, eventName, rav, ep_title) -> {day: {'event|rav|title': n}}."""
    out: dict[str, dict[str, int]] = {}
    for row in rows:
        d, ev, rav, title = [x.get("value", "") for x in row["dimensionValues"]]
        if rav in ("", "(not set)"):
            continue
        n = int(row["metricValues"][0]["value"])
        day = out.setdefault(_ga_day(d), {})
        key = f"{ev}|{rav.replace('|', ' ')}|{title}"
        day[key] = day.get(key, 0) + n
    return out


def fetch_ga4(start: date, end: date) -> tuple[dict, dict | None, str]:
    """-> (site_page days, site_ep days or None, note).

    site_ep needs the event-scoped custom dimensions `rav` and `ep_title` to
    be declared in the GA4 admin; when they are not, only the per-page
    totals are returned (note says so).
    """
    s = _ga_session()
    prop = ga4_property(s)
    page = parse_ga_page_rows(_run_report(s, prop, start, end, ["date", "eventName", "pagePath"]))
    for day in _each_day(start, end):
        page.setdefault(day.isoformat(), {})
    try:
        ep = parse_ga_ep_rows(_run_report(s, prop, start, end,
                                          ["date", "eventName", "customEvent:rav", "customEvent:ep_title"]))
        for day in _each_day(start, end):
            ep.setdefault(day.isoformat(), {})
        note = "per-course dimensions OK"
    except RuntimeError as exc:
        ep, note = None, f"per-course dimensions unavailable ({str(exc)[:160]})"
    return page, ep, note


def _each_day(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


# --------------------------------------------------------------------------
# Pipeline health (dashboard only) — GitHub Actions runs + live deploy record
# --------------------------------------------------------------------------

GH_API = "https://api.github.com"
# workflow file -> label shown on the dashboard
WATCHED_WORKFLOWS = {
    "repair_missing_audio.yml": "Pipeline (Update Podcast Feeds)",
    "deploy-site.yml": "Déploiement du site",
    "site_health.yml": "Contrôle de santé du site",
    "stats.yml": "Statistiques (espace rav + tableau de bord)",
    "weekly_paracha.yml": "Paracha de la semaine",
    "social_posts.yml": "Posts réseaux sociaux",
}


def _iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def summarize_runs(runs: list[dict], now: datetime, days: int = 7) -> dict:
    """GitHub workflow runs (API objects, any order) -> health summary."""
    since = now - timedelta(days=days)
    rs = sorted((r for r in runs if _iso(r["created_at"]) >= since), key=lambda r: r["created_at"])
    done = [r for r in rs if r.get("status") == "completed"]
    ok = sum(1 for r in done if r.get("conclusion") == "success")
    ko = sum(1 for r in done if r.get("conclusion") in ("failure", "timed_out", "startup_failure"))
    sched = [_iso(r["created_at"]) for r in rs if r.get("event") == "schedule"]
    gaps = [(b - a).total_seconds() / 3600 for a, b in zip(sched, sched[1:])]
    last = rs[-1] if rs else None
    last_ok = next((r for r in reversed(done) if r.get("conclusion") == "success"), None)
    return {
        "runs": len(rs), "success": ok, "failure": ko, "scheduled": len(sched),
        "max_gap_h": round(max(gaps), 1) if gaps else None,
        "last": ({"at": last["created_at"], "status": last.get("status"),
                  "conclusion": last.get("conclusion"), "event": last.get("event"),
                  "url": last.get("html_url")} if last else None),
        "last_success": last_ok["created_at"] if last_ok else None,
    }


def fetch_health(now: datetime | None = None, session=None, days: int = 7) -> dict:
    """Health snapshot for the dashboard. Needs GITHUB_TOKEN + GITHUB_REPOSITORY
    (Actions provides both); the deploy record is read from the live site."""
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    if not token or not repo:
        raise SourceUnavailable("GITHUB_TOKEN / GITHUB_REPOSITORY absent")
    import requests
    s = session or requests.Session()
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    workflows = []
    for wf, label in WATCHED_WORKFLOWS.items():
        runs = []
        for page in range(1, 6):
            r = s.get(f"{GH_API}/repos/{repo}/actions/workflows/{wf}/runs", headers=headers, timeout=30,
                      params={"per_page": 100, "page": page, "created": f">={since}"})
            if r.status_code == 404:
                break
            r.raise_for_status()
            batch = r.json().get("workflow_runs") or []
            runs += batch
            if len(batch) < 100:
                break
        workflows.append({"file": wf, "label": label, **summarize_runs(runs, now, days)})
    deploy = None
    try:
        r = s.get(f"{core.SITE_URL}/_deploy.json", timeout=30)
        if r.ok:
            j = r.json()
            deploy = {k: j.get(k) for k in ("built_at", "run_id", "files", "state_generation", "event")}
    except Exception as exc:  # the live record is a nice-to-have
        deploy = {"error": str(exc)[:200]}
    return {"available": True, "at": now.isoformat(timespec="seconds"), "days": days,
            "repo": repo, "workflows": workflows, "deploy": deploy}
