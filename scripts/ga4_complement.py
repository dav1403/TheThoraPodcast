"""Complement to ga4_history.py: crossed reports for the quality review (TTP-03-A.1).

    python scripts/ga4_complement.py --request R.json --pub K.pem --out F.bin

Same rules as ga4_history.py (read only, one sealed file, no figure in logs).
The request file says which set to run. `cloudflare_hours` adds, per hour, how
many MP3 requests and distinct files the existing counter saw: no object name.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ga4_history as g

USE = ["totalUsers", "sessions", "engagedSessions", "screenPageViews", "userEngagementDuration"]
LISTEN = ["eventCount", "totalUsers"]


def only(dim, values):
    return {"filter": {"fieldName": dim, "inListFilter": {"values": values}}}


def has(dim, text):
    return {"filter": {"fieldName": dim, "stringFilter": {"matchType": "CONTAINS", "value": text}}}


def both(*f):
    return {"andGroup": {"expressions": list(f)}}


PLAY = only("eventName", g.AUDIO)
AI = has("sessionSource", "chatgpt")
READER = only("country", ["Israel", "France"])

# name, dimensions, metrics, filter, first valid day
EXPLORE = [
    ("signature", ["country", "browser", "operatingSystem", "operatingSystemVersion", "deviceCategory",
                   "screenResolution", "language", "sessionSource", "hostName"], USE, None, None),
    ("signature_day", ["date", "country", "browser", "operatingSystem", "screenResolution", "sessionSource",
                       "hostName"], USE, None, None),
    ("hour", ["dateHour", "country", "operatingSystem", "browser"], USE, None, None),
    ("play_minute", ["dateHourMinute", "eventName", "country", "deviceCategory", "operatingSystem", "browser",
                     "sessionSource", "newVsReturning", "pagePath"], LISTEN, PLAY, None),
    ("play_title", ["dateHourMinute", "eventName", "customEvent:rav", "customEvent:ep_title", "country",
                    "operatingSystem", "sessionSource", "pagePath"], LISTEN, PLAY, g.CUSTOM_DIMS_FROM),
    ("play_cohort", ["firstSessionDate", "eventName", "country", "operatingSystem", "browser"], LISTEN, PLAY, None),
    ("ai_visit", ["dateHourMinute", "landingPage", "country", "deviceCategory", "operatingSystem", "browser",
                  "sessionMedium", "newVsReturning"], USE, AI, None),
    ("ai_month", ["yearMonth", "sessionSource", "sessionMedium"], USE, AI, None),
    ("ai_landing", ["landingPage"], USE, AI, None),
    ("ai_event", ["eventName"], LISTEN, AI, None),
    ("ai_language", ["language", "country"], USE, AI, None),
    ("ai_first", ["firstUserSource", "firstUserMedium"], USE, AI, None),
    ("landing_source", ["sessionSource", "landingPage"], USE,
     {"notExpression": only("sessionSource", ["(direct)"])}, None),
    ("around_play", ["dateHourMinute", "eventName", "pagePath", "country", "operatingSystem", "sessionSource",
                     "newVsReturning"], ["eventCount"], READER, date(2026, 10, 1)),
    ("device_cross", ["yearMonth", "country", "deviceCategory", "operatingSystem", "sessionSource"], USE, None, None),
]


def body(dims, metrics, flt, start, end):
    b = {"dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
         "dimensions": [{"name": d} for d in dims], "metrics": [{"name": m} for m in metrics]}
    if dims:
        b["orderBys"] = [{"dimension": {"dimensionName": d}} for d in dims]
    if flt:
        b["dimensionFilter"] = flt
    return b


def collect(session, prop, specs, start, end, log=print, **kw):
    out = {"v": 3, "start": start.isoformat(), "end": end.isoformat(),
           "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "reports": [], "refused": []}
    for name, dims, metrics, flt, since, *window in specs:
        a, b = window[0] if window else (max(start, since) if since else start, end)
        try:
            rep = g.run_report(session, prop, body(dims, metrics, flt, a, b), **kw)
        except g.Refused as exc:
            if exc.status != 400:
                raise
            out["refused"].append(name)
            log(f"::warning::{name}: refused by GA4 (HTTP 400)")
            continue
        out["reports"].append({"report": name, "start": a.isoformat(), "end": b.isoformat(),
                               "columns": [*dims, *metrics], "rows": rep["rows"],
                               "quality": g.quality(rep["metadata"])})
    log("reports: done")
    return out


def cloudflare_hours(days, fetch=None, core=None) -> list[list]:
    """[hour UTC, MP3 requests, distinct files], seen through the counter in service."""
    if fetch is None:
        import stats_core as core
        import stats_sources as src
        fetch = src.fetch_r2_downloads
    rows, real = [], core.downloads_from_hourly

    def spy(cells):
        hours = {}
        for (_, hour), n in cells.items():
            h = hours.setdefault(hour, [0, 0])
            h[0] += n
            h[1] += 1
        kept = real(cells)
        rows.extend([h, *v] for h, v in sorted(hours.items()))
        return kept
    core.downloads_from_hourly = spy
    try:
        for d in days:
            n = fetch([d])[d.isoformat()]
            rows.append([f"{d} kept", sum(n.values()), len(n)])
    finally:
        core.downloads_from_hourly = real
    return rows


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    for o in ("request", "pub", "out"):
        p.add_argument(f"--{o}", required=True)
    a = p.parse_args(argv)
    try:
        req = json.loads(Path(a.request).read_text(encoding="utf-8"))
        start, end = date.fromisoformat(req["start"]), date.fromisoformat(req["end"])
        specs = {"explore": lambda: EXPLORE}[req["set"]]()
        import stats_sources as src
        session = src._ga_session()
        data = collect(session, src.ga4_property(session), specs, start, end)
        if req.get("cloudflare_from"):
            d0 = date.fromisoformat(req["cloudflare_from"])
            try:
                data["cloudflare_hours"] = cloudflare_hours([d0 + timedelta(i) for i in range((end - d0).days + 1)])
                print("cloudflare hours: done")
            except Exception as exc:    # the GA4 part stays usable without it
                print(f"::warning::cloudflare hours unavailable ({type(exc).__name__})")
        Path(a.out).write_bytes(g.seal(Path(a.pub).read_bytes(), data))
        print("sealed export written")
        return 0
    except g.Refused as exc:
        print(f"::error::GA4 refused the request (HTTP {exc.status}); nothing written")
    except Exception as exc:            # messages may hold ids or figures
        print(f"::error::complement failed ({type(exc).__name__}); nothing written")
    return 1


if __name__ == "__main__":
    sys.exit(main())
