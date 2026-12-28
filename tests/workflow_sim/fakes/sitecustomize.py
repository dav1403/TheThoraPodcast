"""Loaded by every Python process of the simulated job: a fake YouTube, no pause,
and no way out to the network except the local fake storage."""
import io
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

if os.environ.get("SIM_WORLD"):
    LOCAL = ("127.0.0.1", "localhost", "::1")
    _getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *a, **k):
        if host not in LOCAL:
            raise OSError(f"SIMULATION: network access refused ({host})")
        return _getaddrinfo(host, *a, **k)

    socket.getaddrinfo = getaddrinfo
    _sleep = time.sleep
    time.sleep = lambda s: _sleep(min(s, 0.01))

    def world():
        with open(os.environ["SIM_WORLD"], encoding="utf-8") as fh:
            return json.load(fh)

    def stamp(hours_ago):
        base = datetime.fromisoformat(world()["now"])
        return (base - timedelta(hours=hours_ago)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def item(v):
        out = {"id": v["id"], "snippet": {"title": "Cours fictif " + v["id"], "description": "", "thumbnails": {},
               "publishedAt": stamp(v.get("age_h", 1)), "liveBroadcastContent": v.get("state", "none")},
               "contentDetails": {"duration": v.get("duration", "PT10M")},
               "status": {"uploadStatus": "processed", "privacyStatus": "public"}}
        if v.get("live"):
            out["liveStreamingDetails"] = {k: stamp(h) for k, h in v["live"].items()}
        return out

    def of_channel(cid):
        vids = [v for v in world()["videos"] if v["channel"] == cid]
        return sorted(vids, key=lambda v: v.get("age_h", 1))

    def answer(url, params=None):
        parts = urllib.parse.urlsplit(url)
        q = {**dict(urllib.parse.parse_qsl(parts.query)), **(params or {})}
        if parts.path.endswith("/feeds/videos.xml"):
            rows = "".join(f"<entry><yt:videoId>{v['id']}</yt:videoId><published>{stamp(v.get('age_h', 1))}</published></entry>"
                           for v in of_channel(q["channel_id"])[:15])
            return "<feed>" + rows + "</feed>"
        if parts.path.endswith("/playlistItems"):
            cid = "UC" + q["playlistId"][2:]
            if cid in world().get("broken_channels", []):
                return json.dumps({"error": {"message": "simulated channel failure"}})
            return json.dumps({"items": [{"snippet": {"resourceId": {"videoId": v["id"]}}} for v in of_channel(cid)[:50]]})
        if parts.path.endswith("/youtube/v3/channels"):
            return json.dumps({"items": [{"snippet": {"title": "Chaine " + q["id"], "description": "", "thumbnails": {}}}]})
        if parts.path.endswith("/youtube/v3/videos"):
            wanted = q["id"].split(",")
            return json.dumps({"items": [item(v) for v in world()["videos"] if v["id"] in wanted]})
        raise urllib.error.URLError("SIMULATION: unknown address " + parts.netloc + parts.path)

    def urlopen(req, *a, **k):
        url = req if isinstance(req, str) else req.full_url
        body = io.BytesIO(answer(url).encode())
        body.status = 200
        return body

    urllib.request.urlopen = urlopen
    try:
        import requests
        import yt_dlp
    except ImportError:
        requests = None
    if requests:
        class Response:
            status_code = 200

            def __init__(self, text):
                self.text, self.content = text, text.encode()

            def json(self):
                return json.loads(self.text)

            def raise_for_status(self):
                pass

        requests.get = lambda url, params=None, **k: Response(answer(url, params))

        class YoutubeDL:
            def __init__(self, opts=None):
                self.opts = opts or {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                if not download:
                    cid, tab = url.rstrip("/").split("/")[-2:]
                    return {"entries": [{"id": v["id"]} for v in of_channel(cid)] if tab == "videos" else []}
                vid = url.split("v=")[-1]
                v = next(v for v in world()["videos"] if v["id"] == vid)
                with open(os.environ["SIM_LOG"], "a", encoding="utf-8") as fh:
                    fh.write(vid + "\n")
                if v.get("error"):
                    raise RuntimeError(v["error"])
                with open(self.opts["outtmpl"].replace("%(id)s.%(ext)s", vid + ".mp3"), "wb") as fh:
                    fh.write(b"\0" * 2048)
                return {"duration": 600}

        yt_dlp.YoutubeDL = YoutubeDL
