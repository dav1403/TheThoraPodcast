"""py tests/preview/perf_search.py <data dir> name=<source dir> [name=...] : search cost on
the real index, versions interleaved, slowed-down CPU (x4), 390 px screen.

<data dir> holds the public home.json, latest.json and search-index.json. Network
time is NOT included (local server): sizes are printed instead. Medians of 5 rounds.
"""
import gzip
import json
import statistics as st
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from playwright.sync_api import sync_playwright

from tests.browser import site_harness as H

data = Path(sys.argv[1])
versions = {k: str(Path(v).resolve()) for k, v in (a.split("=", 1) for a in sys.argv[2:])}
ROUNDS, RATE = 5, 4
real = {n: (data / n).read_bytes() for n in ("home.json", "latest.json", "search-index.json")}
TYPE = """async words => {
  const box = document.getElementById('search'), out = document.getElementById('search-results'), res = {};
  const longs = []; try { new PerformanceObserver(l => l.getEntries().forEach(e => longs.push(e.duration)))
    .observe({entryTypes: ['longtask']}); } catch (_) {}
  const wait = ok => new Promise(r => { (function f() { ok() ? r() : setTimeout(f, 5); })(); });
  const ask = async w => { out.innerHTML = ''; const t = performance.now(); box.value = w;
    box.dispatchEvent(new Event('input')); await wait(() => out.querySelector('.search-results-list')); return performance.now() - t; };
  // 1. text pasted at once, index not loaded   2. following searches
  res.first = await ask(words[0]); res.next = [];
  for (const w of words.slice(1)) { res.next.push(await ask(w)); await new Promise(r => setTimeout(r, 60)); }
  res.longest = Math.max(0, ...longs); res.blocked = longs.reduce((n, x) => n + Math.max(0, x - 50), 0);
  res.heap = performance.memory ? performance.memory.usedJSHeapSize / 1e6 : 0;
  return res; }"""
TYPED = """async () => {   // a listener: taps the box, then types 6 letters, one every 200 ms
  const box = document.getElementById('search'), out = document.getElementById('search-results');
  box.dispatchEvent(new Event('focus')); let t;
  for (let i = 1; i <= 6; i++) { await new Promise(r => setTimeout(r, 200)); box.value = 'emouna'.slice(0, i);
    box.dispatchEvent(new Event('input')); t = performance.now(); }
  await new Promise(r => { (function f() { out.querySelector('.search-results-list') &&
    box.value === 'emouna' && performance.now() - t > 120 ? r() : setTimeout(f, 5); })(); });
  return performance.now() - t; }"""
WORDS = ["emouna", "émouna", "l’amour", "pessah", "אמונה", "rav", "hachem", "chabbat"]
R = {v: {"load": [], "first": [], "typed": [], "next": [], "longest": [], "blocked": [], "heap": []} for v in versions}
with sync_playwright() as p, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    b = p.chromium.launch(args=["--enable-precise-memory-info"])
    sites = {v: H.build_site(Path(tmp) / v, Path(s)) for v, s in versions.items()}
    for v, site in sites.items():
        for n, d in real.items():
            # home.json: each version's own format, so keep what its generator wrote
            if n != "home.json":
                (site / n).write_bytes(d)
    for _ in range(ROUNDS):
        for v, site in sites.items():
            with H.serve(site) as base:
                for kind in ("all", "typed"):
                    c = H.new_context(b, base, viewport={"width": 390, "height": 844})
                    q = c.new_page()
                    q.set_default_timeout(60000)
                    c.new_cdp_session(q).send("Emulation.setCPUThrottlingRate", {"rate": RATE})
                    q.goto(f"{base}/index.html", wait_until="load")
                    q.wait_for_selector("#recents-section, #hero-section", state="attached")
                    if kind == "typed":
                        R[v]["typed"].append(q.evaluate(TYPED))
                    else:
                        R[v]["load"].append(q.evaluate("performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd"))
                        r = q.evaluate(TYPE, WORDS)
                        for k in ("first", "longest", "blocked", "heap"):
                            R[v][k].append(r[k])
                        R[v]["next"].append(st.median(r["next"]))
                    c.close()
    b.close()
out = {v: {k: [round(st.median(x)), round(min(x)), round(max(x))] for k, x in r.items()} for v, r in R.items()}
print("median, min, max ; ms (heap: MB)")
for v, r in out.items():
    print(v, json.dumps(r))
for v, s in versions.items():
    f = (Path(s) / "js/utils.js").read_bytes()
    print(v, "utils.js", len(f), "gzip", len(gzip.compress(f, 6)))
