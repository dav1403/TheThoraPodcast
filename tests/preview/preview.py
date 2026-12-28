"""Isolated preview of a branch, on the real public catalogue.

    py tests/preview/preview.py build <dir> [--ref HEAD] [--only slug,slug] [--full]
    py tests/preview/preview.py serve <dir> [--port 8321] [--lan] [--real-audio]

build   source of --ref + a read-only copy of the public feeds of the live site,
        rendered by the real generator. Needs no secret and writes to <dir> only.
        The 42,000 class pages are rendered when they are opened, by the same
        function on the same data (minutes instead of most of an hour).
        --full writes them all. --only: a few channels; the site is then partial.
serve   serves <dir>. The files stay what production would publish; the isolation
        is applied to what leaves the server:
          - Content-Security-Policy: the browser refuses any other host, so no
            GA4, R2, form, import, social network or third-party API;
          - <link rel="preconnect"> is removed: its purpose is to open a connection
            to Google, R2 or Sefaria as soon as the page loads (precaution: none was
            seen in an automated Chrome);
          - gtag() only fills `window.__ga` (read it in the console);
          - every class sound becomes a local test tone of the real duration;
          - X-Robots-Tag noindex, and a strip on each page naming the version.
        --lan opens it to the home network (a phone); default: this PC only.
        --real-audio plays the real files: they COUNT as listens on R2.
        --offline also refuses the YouTube pictures (i.ytimg.com), the only
        outside host a page may otherwise reach by itself: loading one tells
        Google the address of this PC and the video concerned. It stops clicks
        on outside links too, which no Content-Security-Policy can refuse.
        Always on in a package built by pack.py.

Lives in tests/ on purpose: deploy-site.yml ignores that folder.
"""
from __future__ import annotations

import argparse
import gzip
import http.server
import importlib.util
import json
import math
import os
import pickle
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent.parent
# Clicks and window.open to another site do nothing, and say so.
STAY = ("<script>(function(){var out=function(u){try{u=new URL(u,location.href);"
        "return /^https?:$/.test(u.protocol)&&u.host!==location.host}catch(e){return false}};"
        "var say=function(u){console.info('hors ligne, lien non suivi : '+u);(window.__liens=window.__liens||[]).push(String(u))};"
        "addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href]');"
        "if(a&&out(a.href)){e.preventDefault();say(a.href)}},true);"
        "var open=window.open;window.open=function(u){if(out(u)){say(u);return null}return open.apply(window,arguments)}})()</script>")
LIVE = "https://thetorahpodcast.net/"
AUDIO_URL = re.compile(r"https?://[^\s\"'<>\\]+?\.(?:mp3|m4a)(?=[\"'<\\&?])")
TEXT = {".html", ".js", ".json", ".css", ".svg", ".txt", ".xml"}


# ── build ────────────────────────────────────────────────────────────────────
def _get(rel: str, out: Path) -> str | None:
    f = out / rel
    if f.exists():
        return None
    try:
        req = urllib.request.Request(LIVE + rel, headers={"User-Agent": "Mozilla/5.0"})
        data = urllib.request.urlopen(req, timeout=60).read()
    except OSError as exc:
        return f"{rel}: {exc}"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return None


def _load_generator(site: Path):
    """The generator of the previewed branch, not of this working copy."""
    sys.path.insert(0, str(site / "scripts"))
    spec = importlib.util.spec_from_file_location("ttp_preview_gen", site / "scripts/generate_channel_pages.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen


def generate_lazy(site: Path) -> None:
    """generate_channel_pages.main(), except that a class page is remembered
    (arguments of render_episode_page) instead of rendered and written."""
    os.chdir(site)
    gen = _load_generator(site)
    pages = {}

    class Later(str):
        args = None

    def remember(*args):
        page = Later("")
        page.args = args
        return page

    class LazyPath(type(Path())):
        def write_text(self, data, *a, **k):
            if isinstance(data, Later):
                pages[self.as_posix()] = data.args
                return 0
            return super().write_text(data, *a, **k)

    gen.render_episode_page, gen.Path = remember, LazyPath
    gen.main()
    with open("_pages.pickle", "wb") as f:
        pickle.dump({"pages": pages, "nav": list(gen.NAV_ITEMS)}, f, pickle.HIGHEST_PROTOCOL)


class LazyPages:
    def __init__(self, site: Path):
        self.gen, self.pages, self.lock = None, {}, threading.Lock()
        f = site / "_pages.pickle"
        if f.exists():
            os.chdir(site)                          # the generator reads speakers.json from there
            d = pickle.loads(f.read_bytes())        # written by build(), on this PC
            self.gen, self.pages = _load_generator(site), d["pages"]
            self.gen.NAV_ITEMS[:] = d["nav"]

    def render(self, rel: str) -> str | None:
        args = self.pages.get(rel)
        if not args:
            return None
        with self.lock:
            return self.gen.render_episode_page(*args)


def build(out: Path, ref: str, only: list[str], full: bool = False) -> None:
    if out.exists() and any(out.iterdir()) and not (out / "_preview.json").exists():
        sys.exit(f"{out} is not empty and is not a preview: choose another folder")
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], check=True, capture_output=True).stdout
    sha = git("rev-parse", ref).decode().strip()
    branch = git("rev-parse", "--abbrev-ref", ref).decode().strip() or ref
    (out / "_preview.json").write_text(json.dumps({"ref": branch, "sha": sha, "state": "building"}), "utf-8")
    tmp = out / "_src.tar"
    tmp.write_bytes(git("archive", sha))
    with tarfile.open(tmp) as tar:
        tar.extractall(out, filter="data")
    tmp.unlink()
    for name in ("CNAME", "android", "apps-script", "cloudflare", ".github"):   # never part of a preview
        p = out / name
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)

    channels = json.loads((out / "channels.json").read_text("utf-8-sig"))
    if only:
        channels = [c for c in channels if c["slug"] in only]
        (out / "channels.json").write_text(json.dumps(channels, ensure_ascii=False, indent=2), "utf-8")
    slugs = [c["slug"] for c in channels if c.get("enabled", True)]
    guests = [s["slug"] for s in json.loads((out / "speakers.json").read_text("utf-8-sig"))]
    want = [f"feeds/{s}.entries.json" for s in slugs]
    art = [f"artwork/{s}.png" for s in slugs] + [f"artwork/thumb/{s}.webp" for s in slugs + guests]
    with ThreadPoolExecutor(8) as ex:
        missing = [e for e in ex.map(lambda r: _get(r, out), want) if e]
        no_art = [e for e in ex.map(lambda r: _get(r, out), art) if e]
    if missing:
        sys.exit("feeds not copied:\n" + "\n".join(missing))
    t1 = time.time()
    cmd = ["scripts/generate_channel_pages.py"] if full else [str(Path(__file__).resolve()), "_generate", str(out)]
    subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", *cmd], cwd=out, check=True,
                   stdout=subprocess.DEVNULL)
    durations = {}
    for s in slugs:
        for e in json.loads((out / f"feeds/{s}.entries.json").read_text("utf-8")):
            if e.get("audio_url"):
                durations[unquote(urlsplit(e["audio_url"]).path.rsplit("/", 1)[-1])] = e.get("duration_secs") or 600
    (out / "_durations.json").write_text(json.dumps(durations, ensure_ascii=False), "utf-8")
    (out / "_preview.json").write_text(json.dumps({
        "ref": branch, "sha": sha, "state": "ready", "data": time.strftime("%d/%m/%Y %H:%M"),
        "channels": len(slugs), "episodes": len(durations), "partial": bool(only)}), "utf-8")
    print(f"ready: {branch} @ {sha[:10]}, {len(durations)} classes, copy {t1 - t0:.0f} s, "
          f"generation {time.time() - t1:.0f} s, {len(no_art)} image(s) absent from the live site")


# ── test sound ───────────────────────────────────────────────────────────────
RATE = 8000


def _minute() -> bytes:
    """One beep a second, a higher one every ten: speed and jumps can be heard."""
    buf = bytearray(b"\x80" * RATE * 60)
    for s in range(60):
        freq, length = (880, 0.25) if s % 10 == 0 else (440, 0.08)
        for i in range(int(RATE * length)):
            buf[s * RATE + i] = int(128 + 60 * math.sin(2 * math.pi * freq * i / RATE))
    return bytes(buf)


MINUTE = _minute()


def tone(secs: int, start: int, end: int) -> bytes:
    """Bytes [start, end] of a WAV of `secs` seconds, without building it."""
    n = secs * RATE
    head = (b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE, 1, 8) + b"data" + struct.pack("<I", n))
    out = head[start:end + 1]
    a, b = max(0, start - 44), end - 44
    while a <= b:
        k = a % len(MINUTE)
        part = MINUTE[k:k + b - a + 1]
        out += part
        a += len(part)
    return out


# ── serve ────────────────────────────────────────────────────────────────────
class Handler(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    root: Path
    info: dict
    durations: dict
    lazy: LazyPages
    real_audio = False
    offline = False
    cache: dict = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._answer(True)

    def do_HEAD(self):
        self._answer(False)

    def do_POST(self):
        self._send(403, b"preview: read only", "text/plain", True)

    do_PUT = do_DELETE = do_PATCH = do_POST

    def _answer(self, body):
        path = unquote(urlsplit(self.path).path)
        if path.startswith("/__son__/"):
            return self._sound(path.rsplit("/", 1)[-1], body)
        if path == "/robots.txt":
            return self._send(200, b"User-agent: *\nDisallow: /\n", "text/plain", body)
        f = (self.root / path.lstrip("/")).resolve()
        if f.is_dir():
            f = f / "index.html"
        if self.root in f.parents and not f.is_file():
            page = self.lazy.render(f.relative_to(self.root).as_posix())
            if page:
                return self._send(200, self._page(page).encode("utf-8"), "text/html", body, True)
        if self.root not in f.parents or not f.is_file() or path.startswith(("/.", "/_")) or path == "/sitemap.xml":
            return self._send(404, b"not found", "text/plain", body)
        self._send(200, self._content(f), self.guess_type(str(f)), body, f.suffix in TEXT)

    def _content(self, f: Path) -> bytes:
        st = f.stat()
        key = (str(f), st.st_mtime_ns)
        if key in self.cache:
            return self.cache[key]
        data = f.read_bytes()
        if f.suffix in (".html", ".json"):
            s = data.decode("utf-8", "replace")
            data = (self._page(s) if f.suffix == ".html" else self._local_sound(s)).encode("utf-8")
        if f.suffix == ".json":            # the big indexes are asked for again and again
            self.cache[key] = data
        return data

    def _local_sound(self, s: str) -> str:
        if self.real_audio:
            return s
        return AUDIO_URL.sub(lambda m: "/__son__/" + m[0].split("://", 1)[1], s)

    def _page(self, s: str) -> str:
        s = self._local_sound(s)
        s = re.sub(r'<script async src="https://www\.googletagmanager\.com/[^"]*"></script>', "", s)
        s = re.sub(r'<link rel="(?:preconnect|dns-prefetch)"[^>]*>', "", s)
        i = self.info
        strip = (f'PRÉPRODUCTION · {i["ref"]} · {i["sha"][:10]} · données du {i["data"]}'
                 f'{" · CATALOGUE PARTIEL" if i.get("partial") else ""}'
                 f'{" · DONNÉES FICTIVES" if i.get("fictional") else ""}'
                 f'{" · son réel" if self.real_audio else " · son de test"}'
                 f'{" · hors ligne" if self.offline else ""}')
        head = ('<meta name="robots" content="noindex,nofollow"><script>window.dataLayer=window.dataLayer||[];'
                'window.__ga=window.dataLayer;window.__PREVIEW__=' + json.dumps(i, ensure_ascii=False) + '</script>')
        if self.offline:
            head += STAY
            s = s.replace("url=" + LIVE, "url=/")          # redirect stubs
        s = re.sub(r"<head>", lambda m: m[0] + head, s, count=1)
        bar = ('<div id="preview-strip" dir="ltr" style="background:#b00020;color:#fff;font:600 12px/1.4 sans-serif;'
               'padding:4px 8px;text-align:center;overflow-wrap:anywhere">' + strip + "</div>")
        return re.sub(r"<body[^>]*>", lambda m: m[0] + bar, s, count=1)

    def _sound(self, name, body):
        real_file = self.root / "son" / name        # a package carries a few true MP3 files
        if real_file.is_file() and real_file.parent == self.root / "son":
            data = real_file.read_bytes()
            return self._ranged(len(data), "audio/mpeg", lambda a, b: data[a:b + 1], body)
        if name not in self.durations:
            return self._send(404, b"", "text/plain", body)
        secs = int(self.durations[name])
        self._ranged(44 + secs * RATE, "audio/wav", lambda a, b: tone(secs, a, b), body)

    def _ranged(self, size, ctype, read, body):
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        start, end, status = 0, size - 1, 200
        if m and (m[1] or m[2]):
            status = 206
            if m[1]:
                start, end = int(m[1]), min(int(m[2]) if m[2] else size - 1, size - 1)
            else:
                start = max(0, size - int(m[2]))
            if start >= size:
                return self._send(416, b"", "text/plain", body, extra={"Content-Range": f"bytes */{size}"})
        extra = {"Accept-Ranges": "bytes"}
        if status == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._headers(status, ctype, end - start + 1, extra)
        if not body:
            return
        try:
            while start <= end:
                stop = min(end, start + 262143)
                self.wfile.write(read(start, stop))
                start = stop + 1
        except OSError:
            self.close_connection = True       # the player moved elsewhere

    def _send(self, status, data, ctype, body, text=False, extra=None):
        extra = dict(extra or {})
        if text and "gzip" in self.headers.get("Accept-Encoding", "") and len(data) > 1400:
            data = gzip.compress(data, 5, mtime=0)
            extra["Content-Encoding"] = "gzip"
            extra["Vary"] = "Accept-Encoding"
        if ctype.startswith("text/") or "json" in ctype or "javascript" in ctype:
            ctype += "; charset=utf-8"
        self._headers(status, ctype, len(data), extra)
        if body:
            try:
                self.wfile.write(data)
            except OSError:
                self.close_connection = True

    def _headers(self, status, ctype, length, extra):
        media = "'self' https:" if self.real_audio else "'self'"
        csp = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
               f"img-src 'self' data:{'' if self.offline else ' https://i.ytimg.com'}; font-src 'self' data:; connect-src 'self'; "
               f"media-src {media}; frame-src 'self'; form-action 'none'; base-uri 'self'")
        self.send_response(status)
        for k, v in {"Content-Type": ctype, "Content-Length": length, "Cache-Control": "no-cache",
                     "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": csp, **extra}.items():
            self.send_header(k, str(v))
        self.end_headers()


class Trap(threading.Thread):
    """Lets nothing through and writes down who was called.
    Chromium: every host name is resolved to it. WebKit, Firefox: it is their proxy."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.hosts: list = []
        self.start()

    def launch(self, engine):
        if engine == "chromium":
            return {"args": ["--autoplay-policy=no-user-gesture-required", "--host-resolver-rules=MAP * "
                             + self.url[7:] + ", EXCLUDE 127.0.0.1"]}
        return {"proxy": {"server": self.url, "bypass": "127.0.0.1"}}

    def run(self):
        while True:
            c, _ = self.sock.accept()
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        with c:
            try:
                c.settimeout(5)
                data = c.recv(4096)
                if data[:1] != b"G" and data[:1] != b"C":       # TLS hello (its name is in clear) or a silent connection
                    while len(data) >= 5 and len(data) < 5 + int.from_bytes(data[3:5], "big"):
                        more = c.recv(4096)
                        if not more:
                            break
                        data += more
                    names = (data[i + 3:i + 3 + int.from_bytes(data[i + 1:i + 3], "big")] for i in range(len(data) - 3) if data[i] == 0)
                    name = next((n for n in names if re.fullmatch(rb"(?:[a-z0-9-]+\.)+[a-z]{2,}", n)), b"connexion sans nom")
                    self.hosts.append(name.decode())
                    return
                line = data.split(b"\r\n")[0].decode("latin-1").split(" ")
                if len(line) > 1:
                    self.hosts.append(re.sub(r"^https?://|[:/].*$", "", line[1]))
                c.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def make_server(site: Path, host="127.0.0.1", port=0, real_audio=False, offline=False) -> Server:
    info = json.loads((site / "_preview.json").read_text("utf-8"))
    if info.get("state") != "ready":
        sys.exit("this preview is not complete: build it again")
    h = type("H", (Handler,), {"root": site.resolve(), "info": info, "real_audio": real_audio, "cache": {},
                               "offline": offline or bool(info.get("offline")),
                               "lazy": LazyPages(site.resolve()),
                               "durations": json.loads((site / "_durations.json").read_text("utf-8"))})
    return Server((host, port), h)


def lan_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))        # no packet is sent: only picks the interface
        return s.getsockname()[0]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("dir", type=Path)
    b.add_argument("--ref", default="HEAD")
    b.add_argument("--only", default="")
    b.add_argument("--full", action="store_true")
    g = sub.add_parser("_generate")        # internal: runs inside the previewed folder
    g.add_argument("dir", type=Path)
    s = sub.add_parser("serve")
    s.add_argument("dir", type=Path)
    s.add_argument("--port", type=int, default=8321)
    s.add_argument("--lan", action="store_true")
    s.add_argument("--real-audio", action="store_true")
    s.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    if a.cmd == "_generate":
        return generate_lazy(a.dir)
    if a.cmd == "build":
        return build(a.dir.resolve(), a.ref, [x for x in a.only.split(",") if x], a.full)
    srv = make_server(a.dir, "0.0.0.0" if a.lan else "127.0.0.1", a.port, a.real_audio, a.offline)
    print(f"http://{lan_ip() if a.lan else 'localhost'}:{a.port}/  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
