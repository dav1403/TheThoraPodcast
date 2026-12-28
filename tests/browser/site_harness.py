"""Local copy of the site for browser tests (no network, no real audio).

build_site() renders the real pages with the real generator on
tests/fixtures/; serve() exposes them on localhost with a Range-capable silent
audio file, so a test can seek, resume and reach the end of a class. Every
request that leaves localhost is blocked: no fake listen can reach R2 or GA4.
"""
import contextlib
import http.server
import io
import json
import os
import shutil
import sys
import threading
import time
import wave
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
PAGES = ["index.html", "rabbins.html", "derniers-cours.html", "mes-favoris.html",
         "daf-hayomi.html", "reglages.html", "themes.html", "paracha.html", "bein-hametsarim.html"]
AUDIO_SECS = 600
DIRECT_AUDIO = os.environ.get("TTP_ENGINE", "chromium") != "chromium"


def silent_wav(seconds: int = AUDIO_SECS) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(3000)
        w.writeframes(b"\x80" * (3000 * seconds))
    return buf.getvalue()


def real_ids(ep: dict) -> dict:
    """Same id / file name pattern as the pipeline: `<11 chars>_<title>.mp3`."""
    vid = ep["video_id"].ljust(11, "x")
    return {**ep, "video_id": vid, "audio_url": f"https://cdn.example.com/{vid}_שיעור_é.mp3"}


def build_site(out: Path, source: Path = ROOT) -> Path:
    """Static pages of `source` + everything generate_channel_pages.py writes."""
    out.mkdir(parents=True, exist_ok=True)
    for name in ("channels.json", "speakers.json"):
        shutil.copy(FIXTURES / name, out / name)
    (out / "feeds").mkdir(exist_ok=True)
    for f in (FIXTURES / "feeds").glob("*.entries.json"):
        rows = [real_ids(e) for e in json.loads(f.read_text(encoding="utf-8"))]
        (out / "feeds" / f.name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    shutil.copytree(source / "js", out / "js", dirs_exist_ok=True)
    for page in PAGES:
        shutil.copy(source / page, out / page)
    import subprocess
    subprocess.run([sys.executable, "-X", "utf8", str(source / "scripts" / "generate_channel_pages.py")],
                   cwd=out, check=True, capture_output=True)
    return out


class _Handler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    wav = b""
    audio_delay = 0.0       # slow network, set by a test

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._respond(False)

    def do_GET(self):
        self._respond(True)

    def _respond(self, body: bool):
        path = unquote(urlsplit(self.path).path)
        if path.startswith("/__audio__/"):
            time.sleep(self.audio_delay)
            if "missing" in path:
                return self._send(404, b"", "text/plain", body)
            data, start, status = self.wav, 0, 200
            rng = self.headers.get("Range", "")
            end = len(data) - 1
            if rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                start, end, status = int(a or 0), int(b) if b else end, 206
            extra = {"Accept-Ranges": "bytes"}
            if status == 206:
                extra["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
            return self._send(status, data[start:end + 1], "audio/wav", body, extra)
        f = Path(self.directory) / path.lstrip("/")
        if f.is_dir():
            f = f / "index.html"
        if not f.is_file():
            return self._send(404, b"not found", "text/plain", body)
        data = f.read_bytes()
        # WebKit and Firefox: the media stack does not follow an intercepted
        # request, so the pages point straight at the local sound.
        if DIRECT_AUDIO and f.suffix in (".html", ".json"):
            data = data.replace(b"https://cdn.example.com/",
                                f"http://{self.headers['Host']}/__audio__/".encode())
        self._send(200, data, self.guess_type(str(f)), body)

    def _send(self, status, data, ctype, body, extra=None):
        self.send_response(status)
        if ctype.startswith("text/") or "json" in ctype or "javascript" in ctype:
            ctype += "; charset=utf-8"
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            with contextlib.suppress(OSError):
                self.wfile.write(data)


@contextlib.contextmanager
def serve(directory: Path):
    _Handler.wav = _Handler.wav or silent_wav()
    class Server(http.server.ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass    # the browser drops range requests when it seeks

    srv = Server(("127.0.0.1", 0),
                 lambda *a: _Handler(*a, directory=str(directory)))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}"
    finally:
        srv.shutdown()


def new_context(browser, base: str, **kw):
    """Context whose class audio is the local silent file; the rest is blocked."""
    ctx = browser.new_context(service_workers="block", **kw)

    def route(r):
        url = r.request.url
        if url.startswith(base):
            return r.continue_()
        name = urlsplit(url).path.rsplit("/", 1)[-1]
        if name.endswith(".mp3") and "cdn.example.com" in url:
            return r.fulfill(status=302, headers={"Location": f"{base}/__audio__/{name}",
                                                  "Access-Control-Allow-Origin": "*"})
        return r.abort()
    ctx.route("**/*", route)
    return ctx


def fixture_entries(slug: str) -> list[dict]:
    rows = json.loads((FIXTURES / "feeds" / f"{slug}.entries.json").read_text(encoding="utf-8"))
    return [real_ids(e) for e in rows]
