"""GA4 history export: one-shot, sealed for one recipient, read only.

    python scripts/ga4_history.py export --start D --end D --pub K.pem --out F.bin
        Query the GA4 Data API (readonly scope) and write ONE sealed file.
        Touches neither R2 nor any production file.
    python scripts/ga4_history.py keygen --dir DIR                 (LOCAL ONLY)
    python scripts/ga4_history.py open --file F.bin --key K.pem --out F.json (LOCAL ONLY)

The repository, its logs and its artifacts are public. So:
  * logs carry report names, HTTP status codes and exception class names only
    (no row count, no response body, no property id);
  * the file is sealed with a random AES-256-GCM key, itself sealed for an RSA
    public key. The private key never leaves the owner's PC: nobody else, GitHub
    included, can open the file. It is padded so that its size says nothing.

Unique users are NOT additive: every period (range, month, week, day) is asked
separately to GA4 and must be read as is, never summed.
"""
from __future__ import annotations

import argparse
import calendar
import gzip
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

GA_DATA = "https://analyticsdata.googleapis.com/v1beta"
GA_ADMIN = "https://analyticsadmin.googleapis.com/v1beta"
PAGE = 100_000                  # rows per request (API maximum: 250,000)
PAD = 1 << 20                   # sealed size is a multiple of 1 MiB
MAGIC = b"TTPGA4v2"
CUSTOM_DIMS_FROM = date(2026, 10, 9)   # rav / ep_title declared in GA4 that day
AUDIO = ["audio_play", "audio_complete"]
CLICKS = ["click_platform", "share_click", "channel_request", "click"]

AUDIENCE = ["activeUsers", "newUsers", "totalUsers", "sessions", "engagedSessions",
            "screenPageViews", "userEngagementDuration", "eventCount"]
NON_ADDITIVE = ["activeUsers", "newUsers", "totalUsers", "sessions", "engagedSessions"]

# name, dimensions, metrics, event filter, periods, first valid day
SPECS = [
    ("totals", [], AUDIENCE, None, ("range", "month"), None),
    ("daily", ["date"], AUDIENCE, None, ("month",), None),
    ("weekly", ["isoYearIsoWeek"], AUDIENCE, None, ("range",), None),
    ("rolling", ["date"], ["active1DayUsers", "active7DayUsers", "active28DayUsers"],
     None, ("month",), None),
    ("returning", ["newVsReturning"], AUDIENCE, None, ("range", "month"), None),
    ("host", ["hostName"], AUDIENCE, None, ("range", "month"), None),
    ("browser", ["browser", "operatingSystem", "deviceCategory"],
     ["totalUsers", "sessions", "engagedSessions", "userEngagementDuration"], None, ("range",), None),
    ("country_daily", ["date", "country"], ["totalUsers", "sessions", "engagedSessions"],
     None, ("range",), None),
    ("channel", ["sessionDefaultChannelGroup"], AUDIENCE, None, ("range", "month"), None),
    ("source", ["sessionSource", "sessionMedium"], AUDIENCE, None, ("range", "month"), None),
    ("country", ["country"], AUDIENCE, None, ("range", "month"), None),
    ("language", ["language"], AUDIENCE, None, ("range", "month"), None),
    ("device", ["deviceCategory"], AUDIENCE, None, ("range", "month"), None),
    ("os", ["operatingSystem"], AUDIENCE, None, ("range", "month"), None),
    ("page", ["pagePath"], ["screenPageViews", "activeUsers", "userEngagementDuration"],
     None, ("range", "month"), None),
    ("events", ["eventName"], ["eventCount", "totalUsers"], None, ("range", "month"), None),
    ("events_daily", ["date", "eventName"], ["eventCount", "totalUsers"], None, ("month",), None),
    ("audio_total", ["eventName"], ["eventCount", "totalUsers", "sessions"], AUDIO, ("range", "month"), None),
    ("audio_weekly", ["isoYearIsoWeek", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("audio_hour", ["dateHour", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("audio_host", ["hostName", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("audio_country", ["country", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("audio_language", ["language", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("audio_device", ["deviceCategory", "operatingSystem", "eventName"], ["eventCount", "totalUsers"],
     AUDIO, ("range",), None),
    ("audio_source", ["sessionSource", "sessionMedium", "eventName"], ["eventCount", "totalUsers"],
     AUDIO, ("range",), None),
    ("engaged_country", ["country"], ["eventCount", "totalUsers"], ["user_engagement"], ("range", "month"), None),
    ("audio_detail", ["date", "eventName", "country", "browser", "operatingSystem", "sessionSource", "hostName"],
     ["eventCount", "totalUsers"], AUDIO, ("range",), None),
    ("clicks_page", ["eventName", "pagePath"], ["eventCount", "totalUsers"], CLICKS, ("range", "month"), None),
    ("clicks_platform", ["eventName", "customEvent:platform"], ["eventCount"], ["click_platform"],
     ("range",), None),
    ("clicks_share", ["eventName", "customEvent:method"], ["eventCount"], ["share_click"], ("range",), None),
    ("outbound", ["linkDomain"], ["eventCount", "totalUsers"], ["click"], ("range",), None),
    ("audio_daily", ["date", "eventName"], ["eventCount", "totalUsers"], AUDIO, ("month",), None),
    ("audio_page", ["date", "eventName", "pagePath"], ["eventCount"], AUDIO, ("month",), None),
    ("audio_rav", ["eventName", "customEvent:rav"], ["eventCount", "totalUsers"], AUDIO,
     ("range", "month"), CUSTOM_DIMS_FROM),
    ("audio_course", ["date", "eventName", "customEvent:rav", "customEvent:ep_title"],
     ["eventCount"], AUDIO, ("month",), CUSTOM_DIMS_FROM),
]


class Refused(Exception):
    """GA4 answered with an HTTP error; the body is never kept nor logged."""

    def __init__(self, status: int):
        super().__init__(f"HTTP {status}")
        self.status = status


class Inconsistent(Exception):
    """The rows read do not match what GA4 announced: nothing is written."""


def months(start: date, end: date):
    d = start
    while d <= end:
        last = date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        yield d, min(last, end)
        d = last + timedelta(days=1)


def body_for(spec, start: date, end: date) -> dict:
    _, dims, metrics, events, _, _ = spec
    body = {"dateRanges": [{"startDate": start.isoformat(), "endDate": end.isoformat()}],
            "dimensions": [{"name": d} for d in dims],
            "metrics": [{"name": m} for m in metrics]}
    if dims:                    # stable order: offsets need it
        body["orderBys"] = [{"dimension": {"dimensionName": d}} for d in dims]
    if events:
        body["dimensionFilter"] = {"filter": {"fieldName": "eventName",
                                              "inListFilter": {"values": events}}}
    return body


def post(session, url: str, body: dict, sleep=time.sleep) -> dict:
    for attempt in range(3):
        r = session.post(url, json=body, timeout=120)
        if r.status_code < 400:
            return r.json()
        if r.status_code != 429 and r.status_code < 500:
            break
        if attempt < 2:
            sleep(20 * (attempt + 1))
    raise Refused(r.status_code)


def run_report(session, prop: str, body: dict, page: int = PAGE, sleep=time.sleep) -> dict:
    """Every row of one report, paged until rowCount. Raises Inconsistent on doubt."""
    url = f"{GA_DATA}/{prop}:runReport"
    rows, seen, total, meta = [], set(), None, {}
    while True:
        j = post(session, url, {**body, "limit": page, "offset": len(rows)}, sleep)
        batch = j.get("rows") or []
        count = j.get("rowCount")
        if count is None:
            if batch or rows:
                raise Inconsistent("rowCount missing")
            count = 0
        if total is None:
            total = int(count)
        elif int(count) != total:
            raise Inconsistent("rowCount changed between pages")
        for k, v in (j.get("metadata") or {}).items():
            if v:               # a flag raised on any page stays raised
                meta[k] = v
        for row in batch:
            dims = tuple(x.get("value", "") for x in row.get("dimensionValues") or [])
            if dims in seen:
                raise Inconsistent("duplicate row")
            seen.add(dims)
            rows.append([*dims, *(x.get("value", "") for x in row["metricValues"])])
        if len(rows) > total:
            raise Inconsistent("more rows than rowCount")
        if len(rows) == total:
            return {"rows": rows, "rowCount": total, "metadata": meta}
        if not batch:
            raise Inconsistent("fewer rows than rowCount")


def quality(meta: dict) -> dict:
    return {"other_row": bool(meta.get("dataLossFromOtherRow")),
            "sampled": bool(meta.get("samplingMetadatas")),
            "thresholded": bool(meta.get("subjectToThresholding")),
            "empty_reason": meta.get("emptyReason"), "time_zone": meta.get("timeZone")}


def collect(session, prop: str, start: date, end: date, log=print, page: int = PAGE,
            sleep=time.sleep) -> dict:
    out = {"v": 2, "start": start.isoformat(), "end": end.isoformat(),
           "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "non_additive": NON_ADDITIVE, "reports": [], "refused": []}
    for spec in SPECS:
        name, dims, metrics, _, periods, since = spec
        first = max(start, since) if since else start
        if first > end:
            continue
        spans = [("range", first, end)] if "range" in periods else []
        if "month" in periods:
            spans += [("month", a, b) for a, b in months(first, end)]
        for kind, a, b in spans:
            try:
                rep = run_report(session, prop, body_for(spec, a, b), page, sleep)
            except Refused as exc:
                if exc.status != 400:       # access, quota, outage: stop here
                    raise
                out["refused"].append({"report": name, "period": kind, "start": a.isoformat(),
                                       "status": exc.status})
                log(f"::warning::{name}: refused by GA4 (HTTP 400)")
                break                       # same shape for the other periods
            out["reports"].append({"report": name, "period": kind, "start": a.isoformat(),
                                   "end": b.isoformat(), "columns": [*dims, *metrics],
                                   "rows": rep["rows"], "quality": quality(rep["metadata"])})
        else:
            log(f"{name}: done")
    return out


def describe(session, prop: str) -> dict:
    """Property settings useful to read the figures (sealed with them)."""
    out = {}
    for name, path in (("property", prop), ("retention", f"{prop}/dataRetentionSettings"),
                       ("custom_dimensions", f"{prop}/customDimensions"),
                       ("streams", f"{prop}/dataStreams")):
        r = session.get(f"{GA_ADMIN}/{path}", timeout=60)
        out[name] = r.json() if r.status_code < 400 else {"unavailable": r.status_code}
    return out


# -- sealing ---------------------------------------------------------------

def _oaep():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def seal(pub_pem: bytes, data: dict) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    z = gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
    plain = len(z).to_bytes(8, "big") + z
    plain += b"\0" * (-len(plain) % PAD)
    key, nonce = AESGCM.generate_key(256), os.urandom(12)
    wrapped = load_pem_public_key(pub_pem).encrypt(key, _oaep())
    head = MAGIC + len(wrapped).to_bytes(2, "big") + wrapped + nonce
    return head + AESGCM(key).encrypt(nonce, plain, head)


def unseal(key_pem: bytes, blob: bytes) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    if blob[:8] != MAGIC:
        raise ValueError("not a sealed GA4 export")
    n = 10 + int.from_bytes(blob[8:10], "big")
    key = load_pem_private_key(key_pem, None).decrypt(blob[10:n], _oaep())
    plain = AESGCM(key).decrypt(blob[n:n + 12], blob[n + 12:], blob[:n + 12])
    size = int.from_bytes(plain[:8], "big")
    return json.loads(gzip.decompress(plain[8:8 + size]).decode())


# -- commands --------------------------------------------------------------

def _local_only() -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("CI"):
        raise SystemExit("private data: local use only")


def cmd_export(args) -> int:
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if start > end:
        raise ValueError("start after end")
    out = Path(args.out)
    if out.exists():
        raise FileExistsError("output already there")
    pub = Path(args.pub).read_bytes()
    import stats_sources as src
    session = src._ga_session()
    prop = src.ga4_property(session)
    data = collect(session, prop, start, end)
    data["settings"] = describe(session, prop)
    out.write_bytes(seal(pub, data))
    print("sealed export written")
    return 0        # refused reports are listed in the log and in the file


def cmd_keygen(args) -> int:
    _local_only()
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa
    d = Path(args.dir)
    d.mkdir(parents=True, exist_ok=True)
    priv, pub = d / "ga4_export_private.pem", d / "ga4_export_public.pem"
    if priv.exists():
        raise FileExistsError("key already there")
    k = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    priv.write_bytes(k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    pub.write_bytes(k.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
    print(f"key pair written in {d}")
    return 0


def cmd_open(args) -> int:
    _local_only()
    data = unseal(Path(args.key).read_bytes(), Path(args.file).read_bytes())
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"written: {args.out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, opts in (("export", cmd_export, ("start", "end", "pub", "out")),
                           ("keygen", cmd_keygen, ("dir",)),
                           ("open", cmd_open, ("file", "key", "out"))):
        c = sub.add_parser(name)
        for o in opts:
            c.add_argument(f"--{o}", required=True)
        c.set_defaults(fn=fn)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except Refused as exc:
        print(f"::error::GA4 refused the request (HTTP {exc.status}); nothing written")
    except Inconsistent as exc:             # fixed texts only, no figure
        print(f"::error::inconsistent GA4 answer ({exc}); nothing written")
    except Exception as exc:                # messages may hold ids or figures
        print(f"::error::{args.cmd} failed ({type(exc).__name__}); nothing written")
    return 1


if __name__ == "__main__":
    sys.exit(main())
