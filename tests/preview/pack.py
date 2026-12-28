"""Portable, offline package of a branch, on an entirely fictional catalogue.

    py tests/preview/pack.py <out.zip> [--ref HEAD]

For someone who has neither this PC nor the network: the real pages, the real
js/utils.js and the real generator of --ref, run on invented classes (French and
Hebrew). No real class, rav, picture, sound, key or address of a service is
added. The files of the code are byte for byte those of the commit: MANIFESTE.json
gives the SHA-256 and the git blob of each. Needs git, Pillow and ffmpeg here;
only Python 3.9+ where it is opened.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CODE = ["js/utils.js", "js/channel-request.js", "sw.js", "favicon.png", "manifest.json"] + [p + ".html" for p in (
    "index rabbins derniers-cours mes-favoris reglages themes paracha bein-hametsarim daf-hayomi embed links parasha").split()]
RAVS = [("rav-demo-alef", "Rav Démo Alef", "fr"), ("rav-demo-guimel", "Rav Démo Guimel", "fr"),
        ("collel-demo", "Collel Démo", "fr"), ("rav-demo-bet", "הרב דמו בית", "he"), ("rav-demo-dalet", "הרב דמו דלת", "he")]
SPEAKER = {"slug": "rav-invite-demo", "name": "Rav Invité Démo", "language": "fr",
           "from_channels": ["collel-demo"], "title_patterns": ["rav invité démo"]}
# Spellings a visitor may type or a title may carry: accents, both apostrophes,
# hyphens, spaces, compound words, vowels, geresh.
FR = ["La Émouna au quotidien", "Emouna et confiance", "Le bita'hon en période difficile", "Bita’hon : une définition",
      "Bitahon et effort", "Bita-hon, écrit avec un trait d'union", "L'amour du prochain", "L’amour de l'étude",
      "Roch Hachana : le sens du jour", "Roch-Hachana, écrit avec un trait d'union", "Paracha Vayehi : la bénédiction",
      "Parachat Chemot, premier cours", "Paracha Noah et le déluge", "Lekh-Lekha : partir", "Chabbat : les bougies",
      "Halakha : le lavage des mains", "Daf Hayomi Berakhot 5", "Daf Hayomi Chabbat 12", "Le couple et l'écoute",
      "Éducation : parler à ses enfants", "Bein Hametsarim : les trois semaines", "Tou Bichvat et les fruits",
      "Peut-être demain ? Cours sur la paresse", "Cœur et raison", "Peut-on tout dire ? (questions & réponses)",
      "Un titre volontairement très long pour vérifier que la carte, la barre de lecture et la liste le coupent proprement"]
HE = ["אמונה פשוטה", "חיזוק באֱמוּנָה", "ביטחון בה׳", "בִּטָּחוֹן והשתדלות", "ראש השנה: מהות היום", "ראש-השנה, עם מקף",
      "ראש־השנה, עם מקף עברי", "פרשת ויחי: הברכה", "פרשת שמות, שיעור ראשון", "פרשת לך-לך", "הלכות שבת: הדלקת נרות",
      "דף היומי ברכות ה", "דף היומי שבת יב", "שלום בית והקשבה", "מאמר חז״ל על הענווה", "מאמר חז\"ל על השמחה",
      "בין המצרים: שלושת השבועות", "חינוך ילדים", "אהבת ישראל", "כותרת ארוכה מאוד כדי לבדוק שהכרטיס והנגן חותכים אותה כראוי"]
# Same labels as the real catalogue, or Themes would be empty.
TAGS = {"Emouna": "mouna confiance bita אמונה באֱ ביטחון בִּטָּ", "Paracha": "parach lekh פרשת", "Chabbat": "chabbat : שבת:",
        "Halakha": "halakha הלכות", "Daf Hayomi": "daf דף", "Mariage & Famille": "couple enfants בית ילדים",
        "Roch Hachana & Yom Kippour": "hachana השנה", "Moussar": "amour paresse raison dire ענווה שמחה אהבת", "Etude de Torah": "étude"}
DURATIONS = [180, 600, 1260, 2700, 3900, 240, 960, 5400]
MP3 = {0: 180, 1: 360}          # the two newest classes of the first rav are true MP3 files


def catalogue(out: Path) -> dict:
    """channels.json, speakers.json, feeds/ and pictures: everything is invented."""
    from PIL import Image, ImageDraw
    (out / "feeds").mkdir()
    (out / "artwork/thumb").mkdir(parents=True)
    (out / "vignettes").mkdir()
    channels, seconds = [], {}
    for c, (slug, name, lang) in enumerate(RAVS):
        channels.append({"slug": slug, "youtube_channel_id": "UC" + slug, "podcast_author": name, "podcast_language": lang,
                         "podcast_category": "Religion & Spirituality", "enabled": True, "platforms": {}})
        color = [(23, 86, 118), (122, 62, 29), (41, 98, 61), (92, 45, 110), (120, 30, 50)][c]
        im = Image.new("RGB", (512, 512), color)
        d = ImageDraw.Draw(im)
        for k in range(c + 1):
            d.ellipse((60 + k * 80, 200, 120 + k * 80, 260), fill="white")
        im.save(out / f"artwork/{slug}.png", optimize=True)
        im.resize((256, 256)).save(out / f"artwork/thumb/{slug}.webp")
        im.resize((480, 360)).save(out / f"vignettes/{slug}.jpg", quality=70)
        titles = list(HE if lang == "he" else FR)
        if slug == "collel-demo":
            titles = [t + (" (Rav Invité Démo)" if i % 3 == 0 else "") for i, t in enumerate(titles)] + HE[:6]
        rows, day = [], datetime(2026, 12, 27, 18 - c, tzinfo=timezone.utc)
        for i, title in enumerate(titles):
            vid = f"demo{c}{i:03d}xxx"[:11]
            secs = MP3[i] if c == 0 and i in MP3 else DURATIONS[(i + c) % len(DURATIONS)]
            file = f"{vid}_cours_{c}_{i}.mp3"
            seconds[file] = secs
            rows.append({"video_id": vid, "title": title, "description": f"Cours fictif n° {i + 1}, écrit pour les essais.",
                         "published": (day - timedelta(days=3 * i)).isoformat(), "duration_secs": secs, "file_size": secs * 1000,
                         "audio_url": f"https://audio.invalid/{file}", "thumbnail": f"/vignettes/{slug}.jpg", "tags": [t for t, words in TAGS.items() if any(w in title.lower() for w in words.split() if w != ":")]})
            if c == 0 and i in MP3:
                (out / "son").mkdir(exist_ok=True)
                from preview import tone, RATE
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "wav", "-i", "-", "-map_metadata", "-1", "-fflags", "+bitexact",
                                "-b:a", "8k", str(out / "son" / file)], input=tone(secs, 0, 43 + secs * RATE), check=True)
        (out / f"feeds/{slug}.entries.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    (out / "channels.json").write_text(json.dumps(channels, ensure_ascii=False, indent=1), "utf-8")
    (out / "speakers.json").write_text(json.dumps([SPEAKER], ensure_ascii=False, indent=1), "utf-8")
    return seconds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", type=Path)
    ap.add_argument("--ref", default="HEAD")
    a = ap.parse_args()
    git = lambda *x: subprocess.run(["git", "-C", str(ROOT), *x], check=True, capture_output=True).stdout
    sha = git("rev-parse", a.ref).decode().strip()
    site_sha = git("log", "-1", "--format=%H", sha, "--", "js", "*.html", "scripts/generate_channel_pages.py").decode().strip()
    with tempfile.TemporaryDirectory() as tmp:
        src, top = Path(tmp) / "src", Path(tmp) / "ttp-preprod-portable"
        site = top / "site"
        site.mkdir(parents=True)
        with tarfile.open(fileobj=BytesIO(git("archive", sha))) as tar:
            tar.extractall(src, filter="data")
        for f in CODE:
            (site / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / f, site / f)
        seconds = catalogue(site)
        subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(src / "scripts/generate_channel_pages.py")],
                       cwd=site, check=True, stdout=subprocess.DEVNULL)
        (site / "_durations.json").write_text(json.dumps(seconds), "utf-8")
        (site / "_preview.json").write_text(json.dumps({
            "ref": "ttp04/a-preproduction-ux" if a.ref == "HEAD" else a.ref, "sha": site_sha, "state": "ready",
            "data": time.strftime("%d/%m/%Y"), "channels": len(RAVS), "episodes": len(seconds),
            "fictional": True, "offline": True}), "utf-8")
        shutil.copyfile(HERE / "preview.py", top / "serveur.py")
        shutil.copyfile(HERE / "check_package.py", top / "verifier.py")
        shutil.copyfile(HERE / "PACKAGE.md", top / "LISEZ-MOI.md")
        (top / "generateur").mkdir()
        shutil.copyfile(src / "scripts/generate_channel_pages.py", top / "generateur/generate_channel_pages.py")
        blobs = {x.split("\t")[1]: x.split()[2] for x in git("ls-tree", "-r", sha).decode().splitlines()}
        code = {f: f"site/{f}" for f in CODE} | {"scripts/generate_channel_pages.py": "generateur/generate_channel_pages.py"}
        (top / "MANIFESTE.json").write_text(json.dumps({
            "depot": "dav1403/TheThoraPodcast", "branche": "ttp04/a-preproduction-ux", "commit_du_paquet": sha,
            "dernier_commit_du_site": site_sha, "donnees": "entierement fictives", "cours": len(seconds),
            "code_identique_au_commit": {f: {"fichier": p, "git_blob": blobs[f], "sha256": hashlib.sha256((top / p).read_bytes()).hexdigest()}
                                         for f, p in code.items()}}, ensure_ascii=False, indent=1), "utf-8")
        a.zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(a.zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            files = sorted(p for p in top.rglob("*") if p.is_file())
            for p in files:
                z.write(p, p.relative_to(top.parent).as_posix())
    print(f"{a.zip}: {a.zip.stat().st_size // 1024} KB, {len(files)} files, {len(seconds)} classes, site {site_sha[:10]}")


if __name__ == "__main__":
    main()
