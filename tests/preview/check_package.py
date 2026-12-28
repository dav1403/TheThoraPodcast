"""python verifier.py [--moteur chromium|webkit|firefox] [--appareil "iPhone 13"] [--navigateur CHEMIN]

Rejoue les parcours principaux dans le paquet, sans reseau. Demande Playwright
(pip install playwright). Echoue si une page demande autre chose que ce PC."""
import argparse
import hashlib
import json
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import serveur

ap = argparse.ArgumentParser()
ap.add_argument("--moteur", default="chromium")
ap.add_argument("--appareil", default="")
ap.add_argument("--navigateur")
a = ap.parse_args()
bad = []


# Hebrew in the output, also when Windows redirects it to a file.
sys.stdout.reconfigure(encoding="utf-8")


def check(name, ok, detail=""):
    print(("OK    " if ok else "ECHEC ") + name, detail, flush=True)
    if not ok:
        bad.append(name)


m = json.loads((HERE / "MANIFESTE.json").read_text("utf-8"))
diff = [f for f, x in m["code_identique_au_commit"].items() if hashlib.sha256((HERE / x["fichier"]).read_bytes()).hexdigest() != x["sha256"]
        or hashlib.sha1(b"blob %d\0" % (HERE / x["fichier"]).stat().st_size + (HERE / x["fichier"]).read_bytes()).hexdigest() != x["git_blob"]]
check("code identique au commit " + m["dernier_commit_du_site"][:10], not diff, diff or "")

from playwright.sync_api import sync_playwright

srv = serveur.make_server(HERE / "site")
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{srv.server_port}"
A = "TTPPlayer.audio()"
RESULT = {"index.html": ("#search", "#search-results a.search-result"),
          "derniers-cours.html": ("#search", ".episode-list a.ep-title")}

with sync_playwright() as p:
    opt = {"executable_path": a.navigateur} if a.navigateur else {}
    if a.moteur == "firefox":
        opt["firefox_user_prefs"] = {"media.autoplay.default": 0}
    trap = serveur.Trap()
    br = getattr(p, a.moteur).launch(**trap.launch(a.moteur), **opt)
    dev = dict(p.devices[a.appareil]) if a.appareil else {"viewport": {"width": 390, "height": 844}}
    dev.pop("default_browser_type", None)
    blocked, sent, errs = set(), [], []

    def new():
        c = br.new_context(**dev)
        c.expose_function("__blocked", lambda u: blocked.add(urlsplit(u).hostname or u))
        c.add_init_script("addEventListener('securitypolicyviolation', e => __blocked(e.blockedURI))")
        q = c.new_page()
        q.set_default_timeout(10000)
        out = lambda r: urlsplit(r.url).scheme.startswith("http") and urlsplit(r.url).hostname != "127.0.0.1"
        c.on("requestfinished", lambda r: sent.append(r.url) if out(r) else None)
        # WebKit reports the service worker script when the page is left while it loads.
        q.on("pageerror", lambda e: errs.append(f"{q.url}: {e}") if "sw.js" not in str(e) else None)
        return q

    def until(q, js, secs=10):          # wait_for_function needs eval, which the site rule refuses
        for _ in range(int(secs * 10)):
            if q.evaluate(js):
                return True
            q.wait_for_timeout(100)
        return False

    def playing(q, after=0):
        return until(q, f"!!{A} && !{A}.paused && !{A}.seeking && {A}.currentTime > {after}")

    # Witness: the trap must see a call, or its silence would prove nothing.
    q = new()
    q.route("**/temoin", lambda r: r.fulfill(content_type="text/html", body='<img src="https://temoin.invalid/x">'))
    q.goto(B + "/temoin")
    until(q, "false", 1)
    check("temoin : le piege voit une connexion", "temoin.invalid" in trap.hosts)
    q.context.close()
    trap.hosts.clear()

    q = new()
    pages = ["index", "rabbins", "derniers-cours", "mes-favoris", "reglages", "themes", "paracha", "bein-hametsarim", "daf-hayomi",
             "embed.html?slug=rav-demo-alef", "rav-demo-alef", "rav-demo-bet", "rav-invite-demo"]
    pages = [x if ".html" in x else x + ".html" for x in pages]
    q.goto(B + "/rav-demo-alef.html")
    rows = json.loads((HERE / "site/search-index.json").read_text("utf-8"))
    url = {r["t"]: "/" + r["u"].lstrip("/") for r in rows if r["c"] == "Rav Démo Alef"}
    first, second = list(url)[:2]
    wrong = []
    for x in pages + [url[first]]:
        r = q.goto(f"{B}/{x.lstrip('/')}")
        q.wait_for_timeout(500)
        if r.status != 200 or q.locator("#preview-strip").count() != 1:
            wrong.append(x)
    check(f"{len(pages) + 1} pages ouvertes, bandeau present", not wrong, wrong or "")

    q.goto(B + "/index.html")
    sw = q.evaluate("""() => !navigator.serviceWorker ? 'absent' : Promise.race([navigator.serviceWorker.ready.then(() => 'actif'),
      new Promise(r => setTimeout(() => r('non installe'), 8000))])""")
    check("service worker", sw == "actif" or (sw == "absent" and a.moteur != "chromium"), sw)
    q.evaluate("""() => { const x = document.createElement('a'); x.href = 'https://example.com/'; x.textContent = 'x';
      document.body.appendChild(x); x.click(); window.open('https://example.com/'); }""")
    q.wait_for_timeout(500)
    check("lien exterieur non suivi", q.url.startswith(B) and q.evaluate("(window.__liens || []).length") == 2)

    groups = [["emouna", "émouna", "ÉMOUNA"], ["bitahon", "bita'hon", "bita’hon"], ["bita-hon", "bita hon"], ["l'amour", "l’amour"],
              ["roch hachana", "roch-hachana"], ["אמונה", "אֱמוּנָה"], ["ראש השנה", "ראש-השנה", "ראש־השנה"], ["חז\"ל", "חז״ל"], ["coeur", "cœur"]]
    count = {}
    for path, (box, res) in RESULT.items():
        q.goto(f"{B}/{path}")
        q.wait_for_timeout(500)
        for g in groups:
            seen = []
            for word in g:
                q.fill(box, word)
                q.wait_for_timeout(700)
                seen.append(q.eval_on_selector_all(res, "e => e.map(x => x.getAttribute('href')).sort()"))
            count[(path, g[0])] = seen[0]
            check(f"{path} : {' = '.join(g)}", len(seen[0]) > 0 and all(s == seen[0] for s in seen), f"{len(seen[0])} cours")
        # Known limit, kept on purpose (document 06): a hyphen counts as a space.
        check(f"{path} : limite connue, bita-hon et bitahon different", count[(path, "bita-hon")] != count[(path, "bitahon")])

    q = new()                           # resume
    q.goto(B + url[second])
    q.click("#ep-play-main")
    check("un vrai fichier MP3 se lit", playing(q), q.evaluate(f"{A}.currentSrc.split('/').pop()"))
    q.evaluate(f"{A}.currentTime = 200")
    until(q, f"!{A}.seeking && {A}.currentTime > 201")
    until(q, "!!localStorage.getItem('ttp_now_playing')")
    q.wait_for_timeout(4500)
    left = q.evaluate(f"{A}.currentTime")
    q.goto(B + "/index.html")
    q.click("#ttp-play-btn")
    playing(q, 100)
    back = q.evaluate(f"{A}.currentTime")
    check("reprise depuis la barre, sur une autre page", abs(back - left) < 8, f"quitte a {left:.0f} s, repris a {back:.0f} s")
    q.goto(B + url[second])
    q.click("#ep-play-main")
    playing(q, 100)
    check("reprise depuis la page du cours", q.evaluate(f"{A}.currentTime") > left - 5)

    q.click("#ttp-speed-btn")           # speed
    want = q.evaluate(f"{A}.playbackRate")
    q.goto(B + url[first])
    q.click("#ep-play-main")
    playing(q)
    got = q.evaluate(f"[{A}.playbackRate, document.getElementById('ttp-speed-btn').textContent]")
    check("vitesse conservee sur un autre cours", want != 1 and got[0] == want, got)

    q.evaluate(f"{A}.currentTime = {A}.duration - 2")   # end of class
    done = until(q, f"{A}.ended || {A}.currentSrc.indexOf('_0_0.') < 0", 15)
    check("fin d'un cours atteinte", done)

    q = new()                           # favourites, my feed, language
    q.goto(B + "/index.html")
    q.evaluate("""([s, u]) => { localStorage.setItem('ttp_favorite_ravs', JSON.stringify([s]));
      localStorage.setItem('ttp_favorite_episodes', JSON.stringify([{id: 'demo0000xxx', title: 'Favori', ch: 'Rav Démo Alef', url: u}])); }""",
               ["rav-demo-alef", url[first]])
    q.goto(B + "/mes-favoris.html")
    q.wait_for_timeout(600)
    check("cours favori affiche", q.locator("#favorites-section a.fav-card-title").count() == 1)
    check("rav suivi conserve", q.evaluate("getFavoriteRavs().join()") == "rav-demo-alef")
    langs = {}
    for lang in ("fr", "he"):
        q.evaluate("l => TTPPrefs.set('courseLang', l)", lang)
        q.goto(B + "/index.html")
        until(q, "!!document.getElementById('search-results')")     # typed earlier, the text waits for the next key
        q.fill("#search", "demo" if lang == "fr" else "דמו")
        q.wait_for_timeout(800)
        langs[lang] = q.locator("#search-results a.search-result").count()
    check("filtre de langue, francais puis hebreu", min(langs.values()) > 0, langs)

    check("aucune erreur JavaScript", not errs, errs[:3])
    # A browser also calls its own services (updates...): told apart by the hosts named in the site.
    code = " ".join(f.read_text("utf-8") for f in [*(HERE / "site").glob("*.html"), *(HERE / "site/js").glob("*.js")]) + " i.ytimg.com "
    seen = sorted(h for h in set(trap.hosts) if h and h in code)
    own = sorted(set(trap.hosts) - set(seen) - {""})
    # Our own witness counts as finished in WebKit through the proxy: not the site.
    sent[:] = [u for u in sent if u != "https://temoin.invalid/x"]
    check("aucune requete sortie de ce PC", not sent, sorted(set(sent))[:5])
    check("aucune connexion tentee par le site vers l'exterieur", not seen, seen)
    if own:
        print("Appels propres au navigateur, bloques eux aussi :", ", ".join(own))
    print("Adresses exterieures demandees par le code et refusees par le navigateur :",
          ", ".join(sorted(blocked)) or "aucune")
    br.close()
print("\nPAQUET", "KO : " + ", ".join(bad) if bad else "OK", "|", a.moteur, a.appareil)
sys.exit(bool(bad))
