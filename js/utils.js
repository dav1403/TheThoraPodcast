/**
 * utils.js — shared utilities for all static pages.
 * Requires `window.lang` ('fr' | 'he') to be set by the page before use.
 */

// Several pages (index, derniers-cours, rabbins, generated channel pages) declare
// the UI language with a top-level `let lang`, which does NOT create `window.lang`.
// Every helper below reads `window.lang`, so on those pages the injected menu labels,
// dates, durations and player strings stayed in French in EN/HE. Pages that set
// `window.lang` / `var lang` themselves are untouched (property already defined).
if (typeof window.lang === 'undefined') {
  try { window.lang = localStorage.getItem('lang') || 'fr'; } catch (e) { window.lang = 'fr'; }
}

// Titles/descriptions are content in the channel's own language (mostly French) shown
// inside an RTL page in Hebrew: with the page's RTL base direction the punctuation
// jumps to the wrong end ("...ARRIVER" for "ARRIVER...") and wrapped lines reorder.
// `plaintext` resolves the direction of each text from its own first strong character.
(function () {
  function inject() {
    if (document.getElementById('ttp-bidi-css')) return;
    var s = document.createElement('style');
    s.id = 'ttp-bidi-css';
    s.textContent = '.ep-title,.hero-title,.recent-card-title,.ep-channel-name,.ep-desc,' +
      '#player-title,#player-channel{unicode-bidi:plaintext}';
    document.head.appendChild(s);
  }
  if (document.head) inject(); else document.addEventListener('DOMContentLoaded', inject);
})();

// Storage blocked (strict privacy settings): reading `localStorage` throws and
// every page script would stop there. Fall back to a memory that lasts one page.
(function () {
  try { localStorage.getItem('lang'); return; } catch (_) {}
  var mem = {};
  try {
    Object.defineProperty(window, 'localStorage', { configurable: true, value: {
      getItem: function (k) { return Object.prototype.hasOwnProperty.call(mem, k) ? mem[k] : null; },
      setItem: function (k, v) { mem[k] = String(v); },
      removeItem: function (k) { delete mem[k]; },
      clear: function () { mem = {}; },
      key: function (i) { return Object.keys(mem)[i] || null; },
      get length() { return Object.keys(mem).length; }
    } });
  } catch (_) {}
})();

// Old ingestions stored YouTube entities in titles/descriptions (&#39;, &quot;).
// Stored values are kept as is (URLs and file names derive from them), so they are
// decoded once at display time. Only `;`-terminated entities: URLs stay intact.
var _entityBox = null;
function decodeEntities(s) {
  s = String(s == null ? '' : s);
  if (s.indexOf('&') === -1) return s;
  return s.replace(/&(#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);/gi, function (m) {
    _entityBox = _entityBox || document.createElement('textarea');
    _entityBox.innerHTML = m;
    return _entityBox.value;
  });
}

function escapeHtml(s) {
  return _escapeRaw(decodeEntities(s));
}

// No entity decoding: for JSON embedded in an attribute.
function _escapeRaw(s) {
  return String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// ─── Search normalisation ────────────────────────────────────────────────────
// SINGLE rule for the title/rav searches: what is typed and what is searched go
// through it, so an accent, a capital, an iPhone apostrophe, Hebrew vowels, a
// geresh or a hyphen never change the results. Comparison only: titles are
// displayed as stored. Not slugify(): that one names the pages, never touch it.
// Written with plain ranges: twice as fast as \p{} on the 42,000 titles.
var _NORM_DROP = /[\u0300-\u036f\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufe00-\ufe0f\ufeff'’‘‛ʼʻ`´′"“”„«»″׳״]+/g;
var _NORM_SPACE = /[\s\-\u2010-\u2015\u05be\ufe58\ufe63\uff0d]+/g;
// Each step runs only on the titles that need it (plain ASCII and bare Hebrew
// letters are most of the catalogue): same result, a third less work.
var _NORM_DROP_ANY = new RegExp(_NORM_DROP.source);
var _NORM_SPACE_ANY = /[\t-\r\-\u00a0\u05be]| {2}|[\u1680-\uffff]/;
function searchNorm(s) {
  s = decodeEntities(s).toLowerCase();
  if (/[^\x00-\x7f\u05d0-\u05ea]/.test(s)) {
    s = s.normalize('NFD').replace(/œ/g, 'oe').replace(/æ/g, 'ae');
  }
  if (_NORM_DROP_ANY.test(s)) s = s.replace(_NORM_DROP, '');
  if (_NORM_SPACE_ANY.test(s)) s = s.replace(_NORM_SPACE, ' ');
  return s.trim();
}

// Adds the normalised title / rav name (`nt`, `nc`) to the rows of
// search-index.json, in slices, so a phone never freezes while it types.
function prepareSearchRows(rows) {
  if (!Array.isArray(rows)) return Promise.resolve([]);
  var names = {}, i = 0;
  return new Promise(function (done) {
    (function slice() {
      for (var end = Math.min(i + 1500, rows.length); i < end; i++) {
        var r = rows[i], c = r.c || '';
        r.nt = searchNorm(r.t);
        r.nc = names['$' + c] || (names['$' + c] = searchNorm(c));
      }
      if (i < rows.length) setTimeout(slice, 0); else done(rows);
    })();
  });
}

function slugify(title, maxLen = 70) {
  return title.toLowerCase().normalize('NFD')
    .replace(/\p{Mn}/gu, '')
    .replace(/[^a-z0-9א-תװ-״]+/gu, '-')
    .replace(/^-+|-+$/g, '').replace(/-+/g, '-')
    .slice(0, maxLen).replace(/-+$/, '');
}

function epUrl(ep, chSlug) {
  var s = slugify(ep.title || '');
  var prefix = chSlug + '-';
  if (s.startsWith(prefix)) s = s.slice(prefix.length) || (ep.video_id || 'episode');
  return chSlug + '/' + s + '-' + (ep.published || '').slice(0, 10) + '.html';
}

function formatDate(iso) {
  var locale = window.lang === 'he' ? 'he-IL' : (window.lang === 'en' ? 'en-US' : 'fr-FR');
  return new Date(iso).toLocaleDateString(locale, { day: 'numeric', month: 'long', year: 'numeric' });
}

function formatDuration(secs) {
  if (!secs || secs <= 0) return '';
  var h = Math.floor(secs / 3600);
  var m = Math.floor((secs % 3600) / 60);
  if (h > 0) return h + 'h' + (m > 0 ? String(m).padStart(2, '0') : '');
  return m + (window.lang === 'he' ? ' דק׳' : ' min');
}

function playIcon() {
  return '<svg viewBox="0 0 10 10" fill="currentColor"><polygon points="2,1 9,5 2,9"/></svg>';
}

function pauseIcon() {
  return '<svg viewBox="0 0 10 10" fill="currentColor"><rect x="1.5" y="1" width="2.5" height="8"/><rect x="6" y="1" width="2.5" height="8"/></svg>';
}

function shareIcon() {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" width="11" height="11">'
    + '<path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/>'
    + '<polyline points="16 6 12 2 8 6"/><line x1="12" y1="2" x2="12" y2="15"/></svg>';
}

// Duration filter labels: the buttons are hard-coded French in index/derniers-cours
// and in the generated channel pages. In Hebrew, "< 5 min" also renders mirrored
// ("min 5 >") inside an RTL row, so use words instead of comparison signs.
function _translateDurButtons() {
  if (window.lang !== 'he' && window.lang !== 'en') return;
  var L = window.lang === 'he'
    ? { all: 'הכול', short: 'עד 5 דק׳', medium: '5–20 דק׳', long: 'מעל 20 דק׳' }
    : { all: 'All', short: '< 5 min', medium: '5–20 min', long: '> 20 min' };
  document.querySelectorAll('.dur-btn[data-dur]').forEach(function (b) {
    var t = L[b.getAttribute('data-dur')];
    if (t) b.textContent = t;
  });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _translateDurButtons);
else _translateDurButtons();

// Channel pages are generated with French row labels baked in ("Écouter", "Partager",
// "17 décembre 2026 - 35 min", "⊞ Intégrer"). Until the generator emits translated
// markup, relabel them at load for EN/HE. Idempotent: only touches the French originals.
function _translateGeneratedRows() {
  var l = window.lang;
  if (l !== 'he' && l !== 'en') return;
  var T = l === 'he'
    ? { listen: 'האזן', share: 'שתף', embed: 'הטמעה', min: ' דק׳' }
    : { listen: 'Listen', share: 'Share', embed: 'Embed', min: ' min' };
  function relabel(el, fr, to) {
    for (var n = el.lastChild; n; n = n.previousSibling) {
      if (n.nodeType === 3 && n.nodeValue.trim() === fr) { n.nodeValue = ' ' + to; return; }
    }
  }
  document.querySelectorAll('.episode .play-btn').forEach(function (b) { relabel(b, 'Écouter', T.listen); });
  document.querySelectorAll('.episode .share-btn').forEach(function (b) { relabel(b, 'Partager', T.share); });
  document.querySelectorAll('.btn-embed').forEach(function (b) {
    if (b.textContent.trim() === '⊞ Intégrer') b.textContent = '⊞ ' + T.embed;
  });
  var frMonth = /(janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)/;
  document.querySelectorAll('time.ep-date[datetime]').forEach(function (el) {
    var txt = el.textContent;
    if (!frMonth.test(txt)) return;
    var i = txt.lastIndexOf(' - ');
    var dur = i >= 0 ? txt.slice(i + 3).replace(/ min$/, T.min) : '';
    el.textContent = formatDate(el.getAttribute('datetime')) + (dur ? ' - ' + dur : '');
  });
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', _translateGeneratedRows);
else _translateGeneratedRows();

// Duration filter — shared by all static pages
var _activeDur = 'all';
function filterDurAll(btn) {
  document.querySelectorAll('.dur-filter .dur-btn').forEach(function(b) { b.classList.remove('active'); });
  btn.classList.add('active');
  _activeDur = btn.dataset.dur;
  document.querySelectorAll('[data-ep-dur]').forEach(function(el) {
    var d = parseInt(el.dataset.epDur) || 0;
    if (_activeDur === 'all')    { el.hidden = false; return; }
    if (_activeDur === 'short')  { el.hidden = !(d > 0 && d < 300); return; }
    if (_activeDur === 'medium') { el.hidden = !(d >= 300 && d <= 1200); return; }
    if (_activeDur === 'long')   { el.hidden = !(d > 1200); return; }
  });
}
function setDur(btn) { filterDurAll(btn); }

// ─── Reusable horizontal carousel ────────────────────────────────────────────
// Drop-in carousel matching the homepage "recents" row. Injects its CSS once so
// it works on any page (static or generated) without per-page styling.
function _injectCarouselCSS() {
  if (document.getElementById('carousel-css')) return;
  var s = document.createElement('style');
  s.id = 'carousel-css';
  s.textContent =
    '.carousel-section{margin:0 0 28px}' +
    '.carousel-section .carousel-label{font-size:.78rem;text-transform:uppercase;letter-spacing:.08em;color:var(--color-text-faint, #999);font-weight:600;margin-bottom:10px}' +
    '.carousel-row{display:flex;gap:12px;overflow-x:auto;padding-bottom:6px;scrollbar-width:thin;scroll-snap-type:x proximity}' +
    '.carousel-row::-webkit-scrollbar{height:4px}' +
    '.carousel-row::-webkit-scrollbar-thumb{background:var(--color-border, #ddd);border-radius:2px}' +
    '.carousel-card{flex-shrink:0;width:150px;background:var(--color-surface, #fff);border-radius:10px;box-shadow:0 1px 4px var(--shadow-card, rgba(0,0,0,.08));overflow:hidden;transition:transform .15s,box-shadow .15s;scroll-snap-align:start}' +
    '.carousel-card:hover{transform:translateY(-2px);box-shadow:0 4px 12px rgba(0,0,0,.12)}' +
    '.carousel-card>a{display:block}' +
    '.carousel-card img{width:100%;height:84px;object-fit:cover;display:block}' +
    '.carousel-card-body{padding:8px 9px 10px}' +
    '.carousel-card-ch{font-size:.66rem;color:var(--color-accent, #e87722);font-weight:600;text-transform:uppercase;letter-spacing:.03em;margin-bottom:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
    '.carousel-card-title{font-size:.8rem;line-height:1.25;color:var(--color-heading, #1a1a2e);text-decoration:none;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}' +
    '.carousel-card-date{font-size:.68rem;color:var(--color-text-disabled, #aaa);margin-top:5px}' +
    '.carousel-card.is-channel{width:128px;text-align:center}' +
    '.carousel-card.is-channel img{height:128px}' +
    '.carousel-card.is-channel .carousel-card-title{-webkit-line-clamp:2;font-weight:600}';
  document.head.appendChild(s);
}

// buildCarousel(label, items) -> HTMLElement | null
//   items: array of { ep, ch } for episode cards, or { ch } for channel ("discover") cards.
//   ch = { slug, name }. Returns null when there are no items.
function buildCarousel(label, items) {
  if (!items || !items.length) return null;
  _injectCarouselCSS();
  var cards = items.map(function(it) {
    var ch = it.ch, ep = it.ep;
    var isChannel = !ep;
    // Pre-computed indexes (home.json recents, latest.json episodes) already
    // carry the episode page URL the generator really wrote; epUrl() only
    // re-derives it from the title when the row comes straight from a feed.
    var href = isChannel ? (escapeHtml(ch.slug) + '.html') : escapeHtml(ep.url || epUrl(ep, ch.slug));
    var img  = (ep && ep.thumbnail) ? escapeHtml(ep.thumbnail) : ('artwork/' + escapeHtml(ch.slug) + '.png');
    var title = escapeHtml(isChannel ? (ch.name || ch.slug) : ep.title);
    return '<div class="carousel-card' + (isChannel ? ' is-channel' : '') + '" data-slug="' + escapeHtml(ch.slug) + '"' +
        (ep && ep.video_id ? ' data-ep-id="' + escapeHtml(ep.video_id) + '"' : '') + '>' +
        '<a href="' + href + '"><img src="' + img + '" alt="" loading="lazy" onerror="this.onerror=null;this.src=\'artwork/' + escapeHtml(ch.slug) + '.png\'"></a>' +
        '<div class="carousel-card-body">' +
          (isChannel ? '' : '<div class="carousel-card-ch">' + escapeHtml(ch.name || '') + '</div>') +
          '<a class="carousel-card-title" href="' + href + '">' + title + '</a>' +
          (ep && ep.published ? '<div class="carousel-card-date">' + formatDate(ep.published) + '</div>' : '') +
        '</div>' +
      '</div>';
  }).join('');
  var section = document.createElement('div');
  section.className = 'carousel-section';
  section.innerHTML = '<div class="carousel-label">' + escapeHtml(label) + '</div><div class="carousel-row">' + cards + '</div>';
  return section;
}

// ─── Tiny i18n helper (fr/he) reading window.lang ────────────────────────────
// Standalone so pages/generated pages can label shared UI without their own I18N.
function _t2(fr, he) { return (window.lang === 'he') ? he : fr; }
// 3-language helper (fr | en | he). Falls back to fr for any other value.
function _t3(fr, en, he) { return window.lang === 'he' ? he : (window.lang === 'en' ? en : fr); }

// ─── Preferences module (single place for every persisted user setting) ──────
// Before this, every page read localStorage by hand ('lang', 'playbackSpeed',
// 'ttp_favorite_*'…). TTPPrefs is the one typed door: it validates values,
// falls back safely when localStorage is unavailable (private mode / iframe),
// and notifies listeners. Add new preferences here, never inline in a page.
//
// Keys owned here:
//   lang             — UI language of the SITE ('fr' | 'en' | 'he')
//   ttp_course_lang  — language SPOKEN in the classes ('all' | 'fr' | 'he')
//   ttp_theme        — colour theme ('auto' | 'light' | 'dark'); 'auto' follows
//                      the OS (prefers-color-scheme). Read BEFORE first paint by
//                      the inline <head> script of the theme-ready pages, which
//                      sets <html data-theme>; TTPTheme below keeps it live.
//   ttp_autoplay_next — play the next class of the list when one ends
//                      ('on' | 'off', see TTPAutoplayNext below)
// The two are deliberately independent: an Israeli may read the site in Hebrew
// and still want the French shiurim, and a French speaker may keep the site in
// French while listening only to Hebrew classes.
window.TTPPrefs = (function () {
  var DEFS = {
    lang:            { key: 'lang',            values: ['fr', 'en', 'he'],  def: 'fr'  },
    courseLang:      { key: 'ttp_course_lang', values: ['all', 'fr', 'he'], def: 'all' },
    theme:           { key: 'ttp_theme',       values: ['auto', 'light', 'dark'], def: 'auto' },
    autoplayNext:    { key: 'ttp_autoplay_next', values: ['on', 'off'], def: 'on' },
  };
  var listeners = {};

  function read(name) {
    var d = DEFS[name];
    var v = null;
    try { v = localStorage.getItem(d.key); } catch (_) {}
    return (d.values.indexOf(v) !== -1) ? v : d.def;
  }
  function write(name, value) {
    var d = DEFS[name];
    if (d.values.indexOf(value) === -1) return read(name);
    try { localStorage.setItem(d.key, value); } catch (_) {}
    (listeners[name] || []).forEach(function (fn) { try { fn(value); } catch (_) {} });
    return value;
  }
  return {
    get:  read,
    set:  write,
    on:   function (name, fn) { (listeners[name] = listeners[name] || []).push(fn); },
    // Shorthands — the two settings read all over the site.
    uiLang:     function () { return read('lang'); },
    courseLang: function () { return read('courseLang'); },   // 'all' | 'fr' | 'he'
    theme:      function () { return read('theme'); },        // 'auto' | 'light' | 'dark'
    autoplayNext: function () { return read('autoplayNext'); },  // 'on' | 'off'
  };
})();

// ─── Theme (light / dark) ────────────────────────────────────────────────────
// The colours live in each page's CSS: `:root` (light) and `[data-theme="dark"]`
// (dark), never here — a :root injected from JS would flash on load. This only
// keeps <html data-theme> in sync after first paint: when the user picks a theme
// in reglages.html, and when the OS switches while the preference is 'auto'.
// Pages without the dark block simply stay light whatever the attribute says.
window.TTPTheme = (function () {
  var mq = (window.matchMedia) ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function resolved(pref) {
    if (pref === 'light' || pref === 'dark') return pref;
    return (mq && mq.matches) ? 'dark' : 'light';
  }
  function apply() {
    document.documentElement.setAttribute('data-theme', resolved(window.TTPPrefs.theme()));
  }
  if (mq) {
    var onOs = function () { if (window.TTPPrefs.theme() === 'auto') apply(); };
    if (mq.addEventListener) mq.addEventListener('change', onOs);
    else if (mq.addListener) mq.addListener(onOs);
  }
  window.TTPPrefs.on('theme', apply);
  return {
    resolved: function () { return resolved(window.TTPPrefs.theme()); },
    set: function (pref) { window.TTPPrefs.set('theme', pref); },
    apply: apply,
  };
})();

// ─── Course language: detection + filtering ──────────────────────────────────
// Mirrors scripts/lang_detect.py EXACTLY (dominant script of the title, channel
// `podcast_language` as the tie-break for letter-less titles). Baked values are
// preferred whenever present, so this fallback only ever runs on the pages that
// read `feeds/<slug>.entries.json`, which carries no per-episode language:
//   • home.json                → ep.lang
//   • search-index.json        → ep.l
//   • search-fts docs rows     → row[5]
//   • mobile/*.json rows       → row[7]
// Only 'fr' and 'he' ever come out — same contract as the Python side.
function _courseScriptCounts(text) {
  var hebrew = 0, latin = 0, s = String(text || '');
  for (var i = 0; i < s.length; i++) {
    var cp = s.charCodeAt(i);
    if (cp >= 0x0590 && cp <= 0x05FF) hebrew++;
    else if (cp < 0x0590 && /\p{L}/u.test(s[i])) latin++;
  }
  return [hebrew, latin];
}

// detectCourseLang(title, fallback) — the JS twin of lang_detect.detect_lang().
function detectCourseLang(title, fallback) {
  var c = _courseScriptCounts(title);
  if (c[0] === 0 && c[1] === 0) return (fallback === 'he') ? 'he' : 'fr';
  return c[0] > c[1] ? 'he' : 'fr';
}

// The language of one episode. `ch` is the channel record (for its
// `podcast_language` fallback) and may be omitted.
function episodeCourseLang(ep, ch) {
  if (!ep) return 'fr';
  if (ep.lang === 'fr' || ep.lang === 'he') return ep.lang;
  if (ep.l === 'fr' || ep.l === 'he') return ep.l;
  var fb = (ch && (ch.podcast_language || ch.lang)) || 'fr';
  return detectCourseLang(ep.title || ep.t || '', fb);
}

// True when the episode must be shown under the current preference.
function courseLangKeeps(ep, ch) {
  var pref = window.TTPPrefs.courseLang();
  return pref === 'all' || episodeCourseLang(ep, ch) === pref;
}

// Filter a raw `feeds/<slug>.entries.json` array. No-op when the pref is 'all',
// so the default path costs nothing.
function filterEntriesByCourseLang(entries, ch) {
  if (window.TTPPrefs.courseLang() === 'all') return entries || [];
  return (entries || []).filter(function (ep) { return courseLangKeeps(ep, ch); });
}

// One-stop fetch used by every page that reads a channel feed: fetches and
// applies the course-language filter, so a page only has to swap its fetch call
// and every list, count and chip downstream follows automatically.
function fetchChannelEntries(ch) {
  var slug = (typeof ch === 'string') ? ch : (ch && ch.slug);
  var chRec = (typeof ch === 'string') ? null : ch;
  return fetch('feeds/' + slug + '.entries.json')
    .then(function (r) { return r.ok ? r.json() : []; })
    .catch(function () { return []; })
    .then(function (entries) { return filterEntriesByCourseLang(entries, chRec); });
}

// ─── home.json — ONE shared, memoised load per page ──────────────────────────
// `home.json` is the pre-built digest of the whole catalogue (stats, channels,
// speakers, recents, spotlight). Several consumers on the same page want it
// (the header line here, plus the page's own boot code), so it is fetched once
// and the promise is shared — two callers never mean two requests.
//
// Absolute path for the same reason as TTP_SETTINGS_URL: this file is also
// loaded from episode pages one directory down (`../js/utils.js`).
var TTP_HOME_URL = '/home.json';
var _ttpHomePromise = null;
function fetchHomeJson() {
  if (!_ttpHomePromise) {
    _ttpHomePromise = fetch(TTP_HOME_URL)
      .then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }
  return _ttpHomePromise;
}

// Pick the count matching the active preference out of a precomputed record
// carrying `<base>`, `<base>_fr` and `<base>_he` (home.json stats/channels/
// spotlight, mobile manifest totals). Falls back to the total when the
// per-language figure is missing (older artefacts).
function courseLangCount(rec, base) {
  if (!rec) return 0;
  base = base || 'count';
  var pref = window.TTPPrefs.courseLang();
  if (pref === 'all') return rec[base] || 0;
  var v = rec[base + '_' + pref];
  return (typeof v === 'number') ? v : (rec[base] || 0);
}

// Last class of a rav, honouring the course-language preference, out of a
// home.json `channels[]` / `speakers[]` record. Returns null when he has no
// class at all (or none in the selected language) — never an invented date.
//
// ⚠️ The suffixed `last_*_fr` / `last_*_he` blocks exist ONLY for the ravs who
// really teach in both languages (build_home_json / _last_class_block): for a
// mono-language rav the suffixed copy would be byte-for-byte identical, so it
// is not emitted. Hence the documented consumer rule applied here: when
// `last_*_<lang>` is missing while `count_<lang> > 0`, the unsuffixed block IS
// that language's last class. Skipping this rule would silently show a French
// class to a visitor filtering on Hebrew.
function courseLangLast(rec) {
  if (!rec) return null;
  var pref = window.TTPPrefs.courseLang();
  var sfx = '';
  if (pref !== 'all') {
    if (!courseLangCount(rec, 'count')) return null;
    if (rec['last_published_' + pref] !== undefined) sfx = '_' + pref;
  }
  if (!rec['last_published' + sfx]) return null;
  return {
    published:     rec['last_published' + sfx],
    title:         rec['last_title' + sfx] || '',
    video_id:      rec['last_video_id' + sfx] || '',
    audio_url:     rec['last_audio_url' + sfx] || '',
    duration_secs: rec['last_duration_secs' + sfx] || 0,
  };
}

// ─── Language controls live in the MENU, not in the header banner ────────────
// Asked for by David (28/08/2026): both language selectors must sit in the site
// menu, not in the header. Same trick as TTPPlayer: the existing `.lang-switch`
// node is MOVED (appendChild), never re-created — so the per-page inline
// `onclick="setLang('fr')"` handlers keep working untouched, on the ~52
// generated pages AND on the hand-written ones, with no regeneration needed.
//
// Two menus exist on this site and BOTH get the controls:
//   • desktop → `.header-nav` (a `.nav-langs` block appended at its end)
//   • mobile  → the slide-in `.mnav-panel` (see _mnavLangSection below), which
//     cannot host the moved node because `.header-nav` is display:none there;
//     it gets its own buttons that simply .click() the real ones.
function _langMenuUiLabel()     { return _t3('Langue', 'Language', 'שפת האתר'); }
function _langMenuCourseLabel() { return _clT('label'); }
function _settingsLabel()       { return _t3('Réglages', 'Settings', 'הגדרות'); }

// The settings page lives at the site root, but this file is also loaded from
// episode pages one directory down (`../js/utils.js`) — hence the absolute path.
var TTP_SETTINGS_URL = '/reglages.html';
function _onSettingsPage() {
  return /\/reglages\.html$/.test(location.pathname);
}

function _injectLangMenuCSS() {
  if (document.getElementById('langmenu-css')) return;
  var s = document.createElement('style');
  s.id = 'langmenu-css';
  s.textContent =
    // Own full-width row at the bottom of the (wrapping flex) desktop nav,
    // separated by a rule so it never reads as one more navigation link.
    '.nav-langs{flex-basis:100%;width:100%;display:flex;flex-direction:column;align-items:center;' +
      'gap:6px;margin-top:12px;padding-top:10px;border-top:1px solid rgba(255,255,255,.14)}' +
    '.nav-lang-row{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px}' +
    '.nav-lang-label{font-size:.68rem;text-transform:uppercase;letter-spacing:.06em;' +
      'color:var(--color-inverse-scrim, rgba(255,255,255,.5));font-weight:600}' +
    '.nav-langs .lang-switch{margin:0}' +
    '.nav-langs .courselang-switch{margin:0}' +
    // The course switch carries its own label; inside the menu the shared
    // `.nav-lang-label` provides it, so hide the duplicate.
    '.nav-langs .courselang-label{display:none}' +
    // ⚙️ entry point to the full settings page, last row of the block.
    '.nav-settings-link{display:inline-flex;align-items:center;gap:6px;text-decoration:none;' +
      'font-size:.75rem;font-weight:600;color:var(--color-on-inverse-dim, rgba(255,255,255,.6));padding:5px 14px;' +
      'border:1px solid var(--color-inverse-border, rgba(255,255,255,.2));border-radius:20px;transition:color .15s,background .15s,border-color .15s}' +
    '.nav-settings-link:hover{color:var(--color-on-inverse, #fff);background:var(--color-inverse-hover, rgba(255,255,255,.1));border-color:var(--color-inverse-scrim, rgba(255,255,255,.5))}' +
    '.nav-settings-link[aria-current=page]{color:var(--color-inverse-bg, #1a1a2e);background:var(--color-on-inverse, #fff);border-color:var(--color-on-inverse, #fff)}';
  document.head.appendChild(s);
}

// Ensures the `.nav-langs` block exists at the end of the desktop nav and that
// the UI-language switch has been moved into it. Returns the block, or null on
// pages without a nav (embed.html…), where callers keep the old header layout.
function _langMenuBox() {
  var header = document.querySelector('header');
  var nav = header && header.querySelector('.header-nav');
  if (!nav) return null;
  _injectLangMenuCSS();
  var box = nav.querySelector('.nav-langs');
  if (!box) {
    box = document.createElement('div');
    box.className = 'nav-langs';
    nav.appendChild(box);
  }
  var uiRow = box.querySelector('[data-lang-row="ui"]');
  var sw = document.querySelector('.lang-switch');
  if (!uiRow && sw) {
    uiRow = document.createElement('div');
    uiRow.className = 'nav-lang-row';
    uiRow.setAttribute('data-lang-row', 'ui');
    var lbl = document.createElement('span');
    lbl.className = 'nav-lang-label';
    lbl.textContent = _langMenuUiLabel();
    uiRow.appendChild(lbl);
    box.insertBefore(uiRow, box.firstChild);
  }
  // MOVE (not clone): keeps the inline handlers and any page listener alive.
  if (uiRow && sw && sw.parentNode !== uiRow) uiRow.appendChild(sw);
  return box;
}

// ─── ⚙️ Settings page link (auto-injected, no page ever edited) ──────────────
// reglages.html gathers the same two preferences on a full-size surface. It is
// reachable from every page — hand-written or generated — because the link is
// appended here, next to the language controls, exactly like the course switch.
function _gearIcon() {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'width="13" height="13" aria-hidden="true" focusable="false">' +
    '<circle cx="12" cy="12" r="3"/>' +
    '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 ' +
      '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 ' +
      '1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a' +
      '1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 ' +
      '0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 ' +
      '0 0 19.4 9v0a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
}

function _settingsLinkEl(cls) {
  var a = document.createElement('a');
  a.className = cls;
  a.href = TTP_SETTINGS_URL;
  a.innerHTML = _gearIcon() + '<span></span>';
  a.querySelector('span').textContent = _settingsLabel();
  if (_onSettingsPage()) a.setAttribute('aria-current', 'page');
  return a;
}

// Idempotent: the last row of the `.nav-langs` block is the settings link.
function _appendSettingsRow(box) {
  if (!box || box.querySelector('[data-lang-row="settings"]')) return;
  var row = document.createElement('div');
  row.className = 'nav-lang-row';
  row.setAttribute('data-lang-row', 'settings');
  row.appendChild(_settingsLinkEl('nav-settings-link'));
  box.appendChild(row);
}

// ─── Course-language control (auto-injected into every page menu) ────────────
// Sits under the UI-language switch, inside the menu. Deliberately worded so it
// can't be read as "language of the site": it carries its own label and spells
// the languages out ("Français"/"Hébreu"), where the site switch shows FR/EN/עב.
var COURSE_LANG_I18N = {
  fr: { label: 'Langue des cours', all: 'Toutes', fr: 'Français', he: 'Hébreu',
        empty: 'Aucun cours dans cette langue ici.', reset: 'Voir toutes les langues' },
  en: { label: 'Language of the classes', all: 'All', fr: 'French', he: 'Hebrew',
        empty: 'No class in this language here.', reset: 'Show all languages' },
  he: { label: 'שפת השיעורים', all: 'הכול', fr: 'צרפתית', he: 'עברית',
        empty: 'אין שיעורים בשפה זו כאן.', reset: 'הצג את כל השפות' },
};
function _clT(k) {
  var d = COURSE_LANG_I18N[window.TTPPrefs.uiLang()] || COURSE_LANG_I18N.fr;
  return d[k] || COURSE_LANG_I18N.fr[k] || k;
}

// Switching the preference reloads: every page computes its lists and counters
// at load from the filtered data, so a reload is both the simplest and the only
// way to guarantee nothing (chips, totals, hero, carousels) is left stale.
function setCourseLang(v) {
  if (v === window.TTPPrefs.courseLang()) return;
  window.TTPPrefs.set('courseLang', v);
  location.reload();
}

function _injectCourseLangCSS() {
  if (document.getElementById('courselang-css')) return;
  var s = document.createElement('style');
  s.id = 'courselang-css';
  s.textContent =
    '.courselang-switch{display:flex;width:fit-content;align-items:center;flex-wrap:wrap;justify-content:center;' +
      'gap:4px;margin:0 auto 14px;padding:4px 10px;border:1px solid rgba(255,255,255,.18);' +
      'border-radius:20px;background:var(--color-inverse-tint, rgba(255,255,255,.05))}' +
    '.courselang-label{font-size:.68rem;text-transform:uppercase;letter-spacing:.06em;' +
      'color:var(--color-inverse-scrim, rgba(255,255,255,.5));font-weight:600;margin-inline-end:4px}' +
    '.courselang-opt{color:rgba(255,255,255,.62);font-size:.75rem;font-weight:600;padding:4px 11px;' +
      'border-radius:16px;border:none;background:none;cursor:pointer;font-family:inherit;' +
      'letter-spacing:.02em;transition:background .15s,color .15s}' +
    '.courselang-opt:hover{color:var(--color-on-inverse, #fff)}' +
    '.courselang-opt.active{background:var(--color-accent, #e87722);color:var(--color-on-accent, #fff)}' +
    '.courselang-empty{max-width:520px;margin:26px auto;padding:18px 20px;text-align:center;' +
      'border:1px dashed #d8d8e0;border-radius:12px;color:var(--color-text-muted, #666);font-size:.9rem}' +
    '.courselang-empty button{margin-top:10px;display:inline-block;border:none;cursor:pointer;' +
      'background:var(--color-accent, #e87722);color:var(--color-on-accent, #fff);font-family:inherit;font-weight:600;font-size:.82rem;' +
      'padding:8px 16px;border-radius:20px}';
  document.head.appendChild(s);
}

// Markup for the "this filter emptied the page" state — never leave a blank
// screen: always offer the way back to "Toutes".
function courseLangEmptyHtml() {
  _injectCourseLangCSS();
  return '<div class="courselang-empty">' + escapeHtml(_clT('empty')) +
    '<br><button type="button" onclick="setCourseLang(\'all\')">' +
    escapeHtml(_clT('reset')) + '</button></div>';
}
// True when the current page has an active (non-'all') course-language filter —
// pages use it to decide between "no result" and "no result *in this language*".
function courseLangFiltering() { return window.TTPPrefs.courseLang() !== 'all'; }

// Factory — a fresh, fully wired course-language switch. Split out of
// _buildCourseLangSwitch so the same control can be built more than once
// (desktop menu + mobile slide-in panel are two separate DOM subtrees).
function _courseLangSwitchEl() {
  _injectCourseLangCSS();
  var cur = window.TTPPrefs.courseLang();
  var box = document.createElement('div');
  box.className = 'courselang-switch';
  box.setAttribute('role', 'group');
  box.setAttribute('aria-label', _clT('label'));
  box.innerHTML = '<span class="courselang-label">' + escapeHtml(_clT('label')) + '</span>' +
    ['all', 'fr', 'he'].map(function (v) {
      return '<button type="button" class="courselang-opt' + (v === cur ? ' active' : '') +
        '" data-course-lang="' + v + '" aria-pressed="' + (v === cur) + '">' +
        escapeHtml(_clT(v)) + '</button>';
    }).join('');
  box.addEventListener('click', function (e) {
    var b = e.target.closest('[data-course-lang]');
    if (b) setCourseLang(b.getAttribute('data-course-lang'));
  });
  return box;
}

function _buildCourseLangSwitch() {
  var menu = _langMenuBox();                                     // moves .lang-switch too
  if (menu) {
    if (!menu.querySelector('[data-lang-row="course"]')) {        // idempotent
      var row = document.createElement('div');
      row.className = 'nav-lang-row';
      row.setAttribute('data-lang-row', 'course');
      var lbl = document.createElement('span');
      lbl.className = 'nav-lang-label';
      lbl.textContent = _langMenuCourseLabel();
      row.appendChild(lbl);
      row.appendChild(_courseLangSwitchEl());
      menu.appendChild(row);
    }
    _appendSettingsRow(menu);                                     // always last
    return;
  }
  // Fallback for pages with no nav (embed.html…): keep the historical header
  // placement rather than dropping the control entirely.
  if (document.querySelector('.courselang-switch')) return;      // idempotent
  var anchor = document.querySelector('header .lang-switch');
  var header = document.querySelector('header');
  if (!anchor && !header) return;
  var box = _courseLangSwitchEl();
  // `.courselang-switch` is display:flex (block-level), so inserting it right
  // after the inline-flex UI-language switch puts it on its own centered row.
  if (anchor && anchor.parentNode) anchor.insertAdjacentElement('afterend', box);
  else header.appendChild(box);
}

// Generated channel pages bake their episode list into static HTML, with the
// course language on each row (`data-ep-lang`, see generate_channel_pages.py).
// Most channels are single-language and nothing happens; the mixed ones
// (Rav-benizri, Nahal-Haim) get their other-language classes hidden, and the
// on-page counter — any [data-ep-count] element — is rewritten to match.
// No-op on pages without the attribute (older, not-yet-regenerated pages).
// Also used by the duration filter of those pages, which writes `hidden` too.
function courseLangRowKeeps(el) {
  var pref = window.TTPPrefs.courseLang();
  var lang = el.getAttribute('data-ep-lang');
  return pref === 'all' || !lang || lang === pref;
}

function _applyCourseLangToStaticList() {
  var rows = document.querySelectorAll('[data-ep-lang]');
  if (!rows.length) return;
  var shown = 0;
  Array.prototype.forEach.call(rows, function (el) {
    var keep = courseLangRowKeeps(el);
    el.hidden = !keep;
    if (keep) shown++;
  });
  Array.prototype.forEach.call(document.querySelectorAll('[data-ep-count]'), function (el) {
    el.textContent = String(shown);
  });
  if (shown === 0) {
    var list = rows[0].parentNode;
    if (list && !list.querySelector('.courselang-empty')) {
      list.insertAdjacentHTML('beforeend', courseLangEmptyHtml());
    }
  }
}

(function initCourseLangSwitch() {
  var run = function () { _buildCourseLangSwitch(); _applyCourseLangToStaticList(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
})();

// ─── Share row (WhatsApp-first) ──────────────────────────────────────────────
// A row of share buttons for an episode/page: WhatsApp (lead), Telegram, email,
// and copy-link. 100% client-side, no third-party tracking script — just plain
// share URLs + clipboard. Fires a GA4 `share_click` event when gtag is present.
function _injectShareCSS() {
  if (document.getElementById('share-css')) return;
  var s = document.createElement('style');
  s.id = 'share-css';
  s.textContent =
    '.share-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0}' +
    '.share-row .share-lbl{font-size:.75rem;color:var(--color-text-subtle, #888);margin-inline-end:2px}' +
    '.share-btn2{display:inline-flex;align-items:center;gap:6px;border:none;cursor:pointer;' +
      'font-family:inherit;font-size:.8rem;font-weight:600;color:var(--color-on-accent, #fff);border-radius:999px;' +
      'padding:7px 13px;text-decoration:none;line-height:1;transition:transform .12s ease,opacity .12s ease}' +
    '.share-btn2:hover{transform:translateY(-1px);opacity:.92}' +
    '.share-btn2 svg{width:15px;height:15px;display:block}' +
    '.share-wa{background:#25d366}.share-tg{background:#2aabee}' +
    '.share-em{background:#6b7280}.share-cp{background:var(--color-primary, #1a1a2e)}';
  document.head.appendChild(s);
}

function _waIcon()  { return '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12.04 2C6.58 2 2.13 6.45 2.13 11.9c0 2.1.55 4.05 1.6 5.8L2 22l4.45-1.17a9.9 9.9 0 0 0 5.6 1.7h.01c5.46 0 9.9-4.45 9.9-9.9C21.96 6.45 17.5 2 12.04 2Zm5.8 14.16c-.24.68-1.4 1.3-1.94 1.34-.5.05-1.13.07-1.82-.11-.42-.13-.96-.31-1.65-.6-2.9-1.26-4.8-4.19-4.95-4.39-.14-.19-1.18-1.57-1.18-3 0-1.42.75-2.12 1.01-2.41.27-.29.58-.36.78-.36.19 0 .39 0 .56.01.18.01.42-.07.66.5.24.58.83 2 .9 2.15.07.14.12.31.02.5-.09.19-.14.31-.28.48-.14.16-.29.36-.42.49-.14.14-.28.29-.12.56.16.27.72 1.18 1.55 1.92 1.06.95 1.96 1.24 2.24 1.38.27.14.43.12.59-.07.16-.19.68-.79.86-1.06.18-.27.36-.22.61-.13.24.09 1.55.73 1.82.86.27.14.45.2.51.31.07.11.07.64-.17 1.32Z"/></svg>'; }
function _tgIcon()  { return '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M21.94 4.5 2.9 11.84c-1.3.52-1.29 1.25-.24 1.57l4.88 1.52 1.88 5.94c.23.63.11.88.77.88.51 0 .74-.24 1.02-.51l2.44-2.37 4.94 3.65c.91.5 1.56.24 1.79-.84l3.24-15.28c.33-1.32-.5-1.92-1.35-1.53Zm-3.9 3.03-8.98 5.66-.55 3.62-.9-3.5 9.53-6c.44-.28.85-.13.53.22Z"/></svg>'; }
function _emIcon()  { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>'; }
function _cpIcon()  { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>'; }

// Fire a lightweight GA4 event if gtag is loaded (no-op otherwise).
function _shareEvent(target, url) {
  try { if (typeof gtag === 'function') gtag('event', 'share_click', { method: target, item_id: url }); } catch (_) {}
}

// Small transient toast, self-contained (creates #ttp-toast if absent).
function shareToast(msg) {
  var el = document.getElementById('ttp-toast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'ttp-toast';
    el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--color-inverse-bg, #1a1a2e);' +
      'color:var(--color-on-inverse, #fff);padding:10px 18px;border-radius:999px;font-size:.85rem;z-index:9999;opacity:0;' +
      'transition:opacity .2s ease;pointer-events:none;box-shadow:0 4px 16px rgba(0,0,0,.28)';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.style.opacity = '1';
  clearTimeout(el._t);
  el._t = setTimeout(function () { el.style.opacity = '0'; }, 2000);
}

// Copy a URL to the clipboard, with a legacy fallback, then toast + GA4.
function shareCopyLink(url) {
  var done = function () { shareToast(_t3('Lien copié !', 'Link copied!', 'הקישור הועתק!')); _shareEvent('copy', url); };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(url).then(done, function () { _shareFallbackCopy(url, done); });
  } else { _shareFallbackCopy(url, done); }
}
function _shareFallbackCopy(url, done) {
  try {
    var ta = document.createElement('textarea');
    ta.value = url; ta.style.cssText = 'position:fixed;top:-1000px';
    document.body.appendChild(ta); ta.select();
    document.execCommand('copy'); document.body.removeChild(ta); done();
  } catch (_) { shareToast(url); }
}

// buildShareRow(url, title, opts) -> HTMLElement
//   url   : absolute episode/page URL to share
//   title : text prepended to the shared message
//   opts  : { compact:true } hides the "Partager" label (for tight card rows)
// WhatsApp leads (David's audience is WhatsApp-first); Telegram + email optional.
function buildShareRow(url, title, opts) {
  _injectShareCSS();
  opts = opts || {};
  var msg = (title ? title + ' — ' : '') + url;
  var wa = 'https://wa.me/?text=' + encodeURIComponent(msg);
  var tg = 'https://t.me/share/url?url=' + encodeURIComponent(url) + '&text=' + encodeURIComponent(title || '');
  var subject = title || _t3('Un cours de Torah', 'A Torah class', 'שיעור תורה');
  var em = 'mailto:?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(msg);

  var row = document.createElement('div');
  row.className = 'share-row';
  var lbl = opts.compact ? '' : '<span class="share-lbl">' + _t3('Partager', 'Share', 'שיתוף') + '</span>';
  row.innerHTML = lbl +
    '<a class="share-btn2 share-wa" target="_blank" rel="noopener" href="' + wa + '" data-share="whatsapp">' +
      _waIcon() + '<span>WhatsApp</span></a>' +
    '<a class="share-btn2 share-tg" target="_blank" rel="noopener" href="' + tg + '" data-share="telegram">' +
      _tgIcon() + '<span>Telegram</span></a>' +
    '<a class="share-btn2 share-em" href="' + em + '" data-share="email">' +
      _emIcon() + '<span>Email</span></a>' +
    '<button type="button" class="share-btn2 share-cp" data-share="copy">' +
      _cpIcon() + '<span>' + _t3('Copier le lien', 'Copy link', 'העתק קישור') + '</span></button>';

  row.querySelector('.share-wa').addEventListener('click', function () { _shareEvent('whatsapp', url); });
  row.querySelector('.share-tg').addEventListener('click', function () { _shareEvent('telegram', url); });
  row.querySelector('.share-em').addEventListener('click', function () { _shareEvent('email', url); });
  row.querySelector('.share-cp').addEventListener('click', function () { shareCopyLink(url); });
  return row;
}

// ─── Resume playback ("Continue where you left off") ──────────────────────────
// The player already persists position under `resume_<epId>` (see index.html /
// generate_channel_pages.py). These helpers read that back for a "Reprendre" UI.
function getResumePosition(epId) {
  var raw = '0';
  try { raw = localStorage.getItem('resume_' + epId) || '0'; } catch (_) {}
  var v = parseInt(raw, 10);
  return (v > 5) ? v : 0;  // ignore <5s (matches the write threshold)
}
function formatMmSs(secs) {
  secs = Math.max(0, Math.floor(secs || 0));
  var m = Math.floor(secs / 60), s = secs % 60;
  return m + ':' + (s < 10 ? '0' : '') + s;
}
// Attach a "Reprendre à mm:ss" banner just above an <audio> element if a saved
// position exists. Clicking it seeks + plays. Non-destructive if none saved.
// Class shortened since, or already in its last seconds: seeking there would fire
// 'ended' at once and tick the class as listened.
function tooLateToResume(pos, dur) {
  return isFinite(dur) && dur > 0 && pos > dur - Math.min(10, dur * 0.1);
}
function attachResumeBanner(audioEl, epId) {
  if (!audioEl || !epId) return;
  var pos = getResumePosition(epId);
  if (!pos) return;
  if (audioEl.previousElementSibling && audioEl.previousElementSibling.classList &&
      audioEl.previousElementSibling.classList.contains('resume-banner')) return; // idempotent
  if (!document.getElementById('resume-css')) {
    var st = document.createElement('style');
    st.id = 'resume-css';
    st.textContent = '.resume-banner{display:inline-flex;align-items:center;gap:7px;background:#fff3e6;' +
      'color:#c65a00;border:1px solid #ffd8ad;border-radius:8px;padding:7px 12px;font-size:.82rem;' +
      'font-weight:600;cursor:pointer;margin-bottom:10px;font-family:inherit}' +
      '.resume-banner:hover{background:#ffe8d1}.resume-banner svg{width:14px;height:14px}';
    document.head.appendChild(st);
  }
  var b = document.createElement('button');
  b.type = 'button';
  b.className = 'resume-banner';
  b.innerHTML = '<svg viewBox="0 0 10 10" fill="currentColor"><polygon points="2,1 9,5 2,9"/></svg>' +
    _t3('Reprendre à ', 'Resume at ', 'המשך מ-') + formatMmSs(pos);
  b.addEventListener('click', function () {   // the player resumes by itself
    if (audioEl.error) audioEl.load();        // first load failed: ask for the sound again
    audioEl.play();
  });
  var again = document.createElement('button');
  again.type = 'button';
  again.className = 'resume-banner resume-restart';
  again.style.marginInlineStart = '8px';
  again.textContent = _t3('Depuis le début', 'From the beginning', 'מההתחלה');
  again.addEventListener('click', function () {
    if (audioEl.error) audioEl.load();
    window.TTPPlayer.forgetPosition(audioEl, epId);
    audioEl.play();
  });
  audioEl.parentNode.insertBefore(b, audioEl);
  audioEl.parentNode.insertBefore(again, audioEl);
  // At the very end the player starts over (tooLateToResume): promise nothing.
  function check() { if (tooLateToResume(pos, audioEl.duration)) { b.remove(); again.remove(); } }
  audioEl.addEventListener('loadedmetadata', check);
  check();
  // Either way in (these buttons, the main one), the offer is over once it plays.
  audioEl.addEventListener('play', function () { b.remove(); again.remove(); }, { once: true });
}

// ─── Favorite EPISODES (localStorage only — no backend, no account) ──────────
// Distinct from favorite RAVS above. Stores rich objects so a "Mes favoris"
// page can list them without re-fetching the catalog.
//   { id, title, ch, url, thumb, date }
var FAV_EPS_KEY = 'ttp_favorite_episodes';

function getFavoriteEpisodes() {
  try {
    var v = JSON.parse(localStorage.getItem(FAV_EPS_KEY) || '[]');
    return Array.isArray(v) ? v : [];
  } catch (_) { return []; }
}
function isFavoriteEpisode(id) {
  return getFavoriteEpisodes().some(function (e) { return e && e.id === id; });
}
// Toggle by id. `meta` (title/ch/url/thumb/date) is stored when adding.
// Returns true if it is now favorited.
function toggleFavoriteEpisode(id, meta) {
  var favs = getFavoriteEpisodes();
  var i = favs.findIndex(function (e) { return e && e.id === id; });
  var nowFav;
  if (i === -1) { favs.unshift(Object.assign({ id: id }, meta || {})); nowFav = true; }
  else { favs.splice(i, 1); nowFav = false; }
  try { localStorage.setItem(FAV_EPS_KEY, JSON.stringify(favs)); } catch (_) {}
  return nowFav;
}

// Markup for an episode favorite-star. `meta` is JSON-embedded so a click can
// persist the full record. Reuses the shared star CSS/SVG from favStar above.
function favEpStarHtml(id, meta, variant) {
  _injectFavCSS();
  var fav = isFavoriteEpisode(id);
  var label = fav ? _t3('Retirer des favoris', 'Remove from favorites', 'הסר מהמועדפים') : _t3('Ajouter aux favoris', 'Add to favorites', 'הוסף למועדפים');
  var m = _escapeRaw(JSON.stringify(meta && meta.title
    ? Object.assign({}, meta, { title: decodeEntities(meta.title) }) : (meta || {})));
  return '<span class="fav-star fav-ep' + (variant ? ' ' + variant : '') + (fav ? ' is-fav' : '') +
    '" role="button" tabindex="0" aria-pressed="' + fav + '" aria-label="' + label +
    '" title="' + label + '" data-fav-ep="' + escapeHtml(id) + '" data-fav-meta="' + m +
    '" onclick="favEpToggle(event,this)" onkeydown="if(event.key===\'Enter\'||event.key===\' \'){favEpToggle(event,this)}">' +
    starSvg(fav) + '</span>';
}

function favEpToggle(evt, el) {
  if (evt) { evt.preventDefault(); evt.stopPropagation(); }
  var id = el.getAttribute('data-fav-ep');
  var meta = {};
  try { meta = JSON.parse(el.getAttribute('data-fav-meta') || '{}'); } catch (_) {}
  var nowFav = toggleFavoriteEpisode(id, meta);
  var label = nowFav ? _t3('Retirer des favoris', 'Remove from favorites', 'הסר מהמועדפים') : _t3('Ajouter aux favoris', 'Add to favorites', 'הוסף למועדפים');
  document.querySelectorAll('.fav-ep').forEach(function (s) {
    if (s.getAttribute('data-fav-ep') !== id) return;
    s.classList.toggle('is-fav', nowFav);
    s.setAttribute('aria-pressed', nowFav);
    s.setAttribute('aria-label', label);
    s.setAttribute('title', label);
    s.innerHTML = starSvg(nowFav);
  });
  document.dispatchEvent(new CustomEvent('favepchange', { detail: { id: id, fav: nowFav } }));
}

// ─── Favorite ravs (localStorage only — no backend, no account) ──────────────
// Persisted as a JSON array of channel/speaker slugs under a single key.
var FAV_RAVS_KEY = 'ttp_favorite_ravs';

function getFavoriteRavs() {
  try {
    var v = JSON.parse(localStorage.getItem(FAV_RAVS_KEY) || '[]');
    return Array.isArray(v) ? v : [];
  } catch (_) { return []; }
}

function isFavoriteRav(slug) {
  return getFavoriteRavs().indexOf(slug) !== -1;
}

// Toggle a slug's favorite state. Returns true if it is now favorited.
function toggleFavoriteRav(slug) {
  var favs = getFavoriteRavs();
  var i = favs.indexOf(slug);
  if (i === -1) favs.push(slug); else favs.splice(i, 1);
  try { localStorage.setItem(FAV_RAVS_KEY, JSON.stringify(favs)); } catch (_) {}
  return i === -1;
}

function starSvg(filled) {
  var pts = '12,2 15.09,8.26 22,9.27 17,14.14 18.18,21.02 12,17.77 5.82,21.02 7,14.14 2,9.27 8.91,8.26';
  return filled
    ? '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><polygon points="' + pts + '"/></svg>'
    : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><polygon points="' + pts + '"/></svg>';
}

// Inject the shared favorite-star CSS once, so any page (static or generated)
// renders stars consistently without duplicating styles.
function _injectFavCSS() {
  if (document.getElementById('fav-css')) return;
  var s = document.createElement('style');
  s.id = 'fav-css';
  s.textContent =
    '.fav-star{display:inline-flex;align-items:center;justify-content:center;cursor:pointer;color:#c4c4cc;width:1.5em;height:1.5em;transition:transform .12s ease,color .12s ease;-webkit-tap-highlight-color:transparent}' +
    '.fav-star svg{width:100%;height:100%;display:block}' +
    '.fav-star:hover{transform:scale(1.15);color:#f5b301}' +
    '.fav-star.is-fav{color:#f5b301}' +
    '.fav-star:focus-visible{outline:2px solid #f5b301;outline-offset:2px;border-radius:4px}' +
    '.fav-star.on-bubble{position:absolute;top:-3px;right:-3px;width:26px;height:26px;padding:4px;background:rgba(255,255,255,.94);border-radius:50%;box-shadow:0 1px 4px rgba(0,0,0,.22)}' +
    '.fav-star.on-channel{vertical-align:middle;margin-inline-start:8px;width:1.5em;height:1.5em}';
  document.head.appendChild(s);
}

// Build the markup for a favorite-star toggle bound to a given slug.
// `variant` is an optional extra class (e.g. 'on-bubble', 'on-channel').
function favStarHtml(slug, variant) {
  _injectFavCSS();
  var fav = isFavoriteRav(slug);
  var label = fav ? 'Retirer des favoris' : 'Ajouter aux favoris';
  return '<span class="fav-star' + (variant ? ' ' + variant : '') + (fav ? ' is-fav' : '') +
    '" role="button" tabindex="0" aria-pressed="' + fav + '" aria-label="' + label +
    '" title="' + label + '" data-fav-slug="' + escapeHtml(slug) +
    '" onclick="favStarToggle(event,this)" onkeydown="if(event.key===\'Enter\'||event.key===\' \'){favStarToggle(event,this)}">' +
    starSvg(fav) + '</span>';
}

// Click/keyboard handler for a favorite star. Toggles the slug, updates every
// star for that slug on the page, and fires a `favchange` event so views
// (e.g. the "Mes favoris" filter) can react.
function favStarToggle(evt, el) {
  if (evt) { evt.preventDefault(); evt.stopPropagation(); }
  var slug = el.getAttribute('data-fav-slug');
  var nowFav = toggleFavoriteRav(slug);
  var label = nowFav ? 'Retirer des favoris' : 'Ajouter aux favoris';
  document.querySelectorAll('.fav-star').forEach(function(s) {
    if (s.getAttribute('data-fav-slug') !== slug) return;
    s.classList.toggle('is-fav', nowFav);
    s.setAttribute('aria-pressed', nowFav);
    s.setAttribute('aria-label', label);
    s.setAttribute('title', label);
    s.innerHTML = starSvg(nowFav);
  });
  document.dispatchEvent(new CustomEvent('favchange', { detail: { slug: slug, fav: nowFav } }));
}

// ─── Mobile slide-in navigation (hamburger) ─────────────────────────────────
// A real off-canvas menu for phones/tablets. Instead of hard-coding a nav into
// every page, this clones the page's existing `.header-nav` into a slide-in
// panel, so any page (static or CI-generated) gets a coherent mobile menu from
// the single shared file — no per-page markup and no regeneration drift.
function _injectMobileNavCSS() {
  if (document.getElementById('mnav-css')) return;
  var s = document.createElement('style');
  s.id = 'mnav-css';
  s.textContent =
    '.mnav-toggle{display:none}.mnav-overlay{display:none}.mnav-panel{display:none}' +
    // Panel interior (rendered only on mobile, where the panel is shown)
    '.mnav-head{display:flex;align-items:center;justify-content:space-between;padding:18px 18px 12px;border-bottom:1px solid var(--color-inverse-border-faint, rgba(255,255,255,.12))}' +
    '.mnav-title{font-size:1.05rem;font-weight:600}' +
    '.mnav-close{background:none;border:none;color:rgba(255,255,255,.72);font-size:1.5rem;line-height:1;cursor:pointer;padding:4px 8px;font-family:inherit}' +
    '.mnav-close:hover{color:var(--color-on-inverse, #fff)}' +
    '.mnav-list{padding:8px 0 40px}' +
    '.mnav-item{display:block;color:rgba(255,255,255,.82);text-decoration:none;font-size:1rem;padding:13px 20px;border:none;background:none;width:100%;text-align:left;font-family:inherit;cursor:pointer;box-sizing:border-box}' +
    '[dir=rtl] .mnav-item{text-align:right}' +
    '.mnav-item:hover{background:rgba(255,255,255,.06);color:var(--color-on-inverse, #fff)}' +
    '.mnav-item.active{color:var(--color-on-inverse, #fff);font-weight:600;box-shadow:inset 3px 0 0 var(--color-accent, #e87722)}' +
    '[dir=rtl] .mnav-item.active{box-shadow:inset -3px 0 0 var(--color-accent, #e87722)}' +
    '.mnav-group{border-bottom:1px solid var(--color-inverse-tint, rgba(255,255,255,.05))}' +
    '.mnav-grouphead{display:flex;align-items:center}' +
    '.mnav-grouplink{flex:1}' +
    '.mnav-acc{background:none;border:none;color:var(--color-on-inverse-dim, rgba(255,255,255,.6));font-size:1rem;padding:13px 20px;cursor:pointer;transition:transform .2s;font-family:inherit}' +
    '.mnav-group.open .mnav-acc{transform:rotate(180deg);color:var(--color-on-inverse, #fff)}' +
    '.mnav-sub{max-height:0;overflow:hidden;transition:max-height .28s ease;background:rgba(0,0,0,.22)}' +
    '.mnav-group.open .mnav-sub{max-height:1400px}' +
    '.mnav-subitem{display:block;color:rgba(255,255,255,.66);text-decoration:none;font-size:.9rem;padding:11px 20px 11px 34px}' +
    '[dir=rtl] .mnav-subitem{padding:11px 34px 11px 20px}' +
    '.mnav-subitem:hover{background:rgba(255,255,255,.06);color:var(--color-on-inverse, #fff)}' +
    // Language block, pinned at the bottom of the panel behind a rule
    '.mnav-langs{margin-top:8px;padding:12px 20px 8px;border-top:1px solid rgba(255,255,255,.14)}' +
    '.mnav-lang-label{display:block;font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;' +
      'color:var(--color-inverse-scrim, rgba(255,255,255,.5));font-weight:600;margin:10px 0 8px}' +
    '.mnav-lang-row{display:flex;flex-wrap:wrap;gap:6px}' +
    '.mnav-lang-opt{min-height:44px;padding:10px 16px;border-radius:22px;font-family:inherit;' +
      'border:1px solid var(--color-inverse-border, rgba(255,255,255,.2));background:var(--color-inverse-tint, rgba(255,255,255,.05));' +
      'color:var(--color-on-inverse-soft, rgba(255,255,255,.78));font-size:.85rem;font-weight:600;cursor:pointer}' +
    '.mnav-lang-opt.active{background:var(--color-accent, #e87722);border-color:var(--color-accent, #e87722);color:var(--color-on-accent, #fff)}' +
    '.mnav-settings-link{display:inline-flex;align-items:center;gap:8px;text-decoration:none;' +
      'margin-top:18px;min-height:44px;padding:10px 16px;border-radius:22px;' +
      'border:1px solid var(--color-inverse-border, rgba(255,255,255,.2));background:var(--color-inverse-tint, rgba(255,255,255,.05));' +
      'color:var(--color-on-inverse-soft, rgba(255,255,255,.78));font-size:.85rem;font-weight:600}' +
    '.mnav-settings-link:hover{color:var(--color-on-inverse, #fff);background:var(--color-inverse-hover, rgba(255,255,255,.1))}' +
    '.mnav-settings-link[aria-current=page]{background:var(--color-accent, #e87722);border-color:var(--color-accent, #e87722);color:var(--color-on-accent, #fff)}' +
    // Show the mobile menu, hide the desktop nav, at tablet width and below
    '@media(max-width:768px){' +
      'header{position:relative}' +
      '.header-nav{display:none!important}' +
      '.mnav-toggle{display:flex;flex-direction:column;justify-content:center;gap:5px;position:absolute;top:16px;left:14px;width:42px;height:42px;padding:10px;background:rgba(255,255,255,.08);border:1px solid var(--color-inverse-border, rgba(255,255,255,.2));border-radius:10px;cursor:pointer;z-index:120}' +
      '[dir=rtl] .mnav-toggle{left:auto;right:14px}' +
      '.mnav-toggle span{display:block;height:2px;width:100%;background:var(--color-on-inverse, #fff);border-radius:2px}' +
      '.mnav-overlay{display:block;position:fixed;inset:0;background:var(--shadow-overlay, rgba(0,0,0,.5));opacity:0;visibility:hidden;transition:opacity .25s ease;z-index:998}' +
      '.mnav-overlay.open{opacity:1;visibility:visible}' +
      '.mnav-panel{display:flex;flex-direction:column;position:fixed;top:0;right:0;height:100%;width:min(84vw,320px);background:#14142a;color:var(--color-on-inverse, #fff);transform:translateX(100%);transition:transform .25s ease;z-index:999;box-shadow:-6px 0 24px rgba(0,0,0,.4);overflow-y:auto;-webkit-overflow-scrolling:touch}' +
      '[dir=rtl] .mnav-panel{right:auto;left:0;transform:translateX(-100%);box-shadow:6px 0 24px rgba(0,0,0,.4)}' +
      '.mnav-panel.open{transform:translateX(0)}' +
    '}' +
    'body.mnav-lock{overflow:hidden}';
  document.head.appendChild(s);
}

// Language block for the slide-in mobile menu. The real `.lang-switch` lives in
// `.header-nav`, which is display:none on mobile, so we cannot move it here:
// instead each button simply .click()s its original, which fires the page's own
// `onclick="setLang(...)"` (localStorage + location.reload) unchanged.
function _mnavLangSection() {
  var wrap = document.createElement('div');
  wrap.className = 'mnav-langs';

  function row(labelText, ariaLabel) {
    var lbl = document.createElement('span');
    lbl.className = 'mnav-lang-label';
    lbl.textContent = labelText;
    var r = document.createElement('div');
    r.className = 'mnav-lang-row';
    r.setAttribute('role', 'group');
    r.setAttribute('aria-label', ariaLabel || labelText);
    wrap.appendChild(lbl);
    wrap.appendChild(r);
    return r;
  }
  function opt(text, isActive, ariaLabel, onClick) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'mnav-lang-opt' + (isActive ? ' active' : '');
    b.textContent = text;
    b.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    if (ariaLabel) b.setAttribute('aria-label', ariaLabel);
    b.addEventListener('click', onClick);
    return b;
  }

  var sw = document.querySelector('.lang-switch');
  if (sw) {
    // Read the active language from TTPPrefs, not from the `.active` class:
    // that class is set by each page's own applyLang(), whose timing varies.
    var cur = window.TTPPrefs.uiLang();
    var uiRow = row(_langMenuUiLabel(), _t3('Langue du site', 'Site language', 'שפת האתר'));
    Array.prototype.forEach.call(sw.querySelectorAll('[data-lang]'), function (orig) {
      var v = orig.getAttribute('data-lang');
      uiRow.appendChild(opt(orig.textContent.trim(), v === cur, null, function () {
        orig.click();
      }));
    });
  }

  var curCourse = window.TTPPrefs.courseLang();
  var cRow = row(_langMenuCourseLabel(), _clT('label'));
  ['all', 'fr', 'he'].forEach(function (v) {
    cRow.appendChild(opt(_clT(v), v === curCourse, null, function () { setCourseLang(v); }));
  });

  // Same ⚙️ entry point as the desktop menu, at the very bottom of the panel.
  wrap.appendChild(_settingsLinkEl('mnav-settings-link'));
  return wrap;
}

function _buildMobileNav() {
  var header = document.querySelector('header');
  var nav = header && header.querySelector('.header-nav');
  if (!header || !nav) return;
  if (header.querySelector('.mnav-toggle')) return; // idempotent

  _injectMobileNavCSS();
  var isHe = document.documentElement.lang === 'he';

  var toggle = document.createElement('button');
  toggle.className = 'mnav-toggle';
  toggle.setAttribute('aria-label', isHe ? 'תפריט' : 'Menu');
  toggle.setAttribute('aria-expanded', 'false');
  toggle.setAttribute('aria-controls', 'mnav-panel');
  toggle.innerHTML = '<span></span><span></span><span></span>';
  header.appendChild(toggle);

  var overlay = document.createElement('div');
  overlay.className = 'mnav-overlay';

  var panel = document.createElement('nav');
  panel.className = 'mnav-panel';
  panel.id = 'mnav-panel';
  panel.setAttribute('aria-label', isHe ? 'ניווט' : 'Navigation');

  var head = document.createElement('div');
  head.className = 'mnav-head';
  var title = document.createElement('span');
  title.className = 'mnav-title';
  title.textContent = isHe ? 'תפריט' : 'Menu';
  var close = document.createElement('button');
  close.className = 'mnav-close';
  close.setAttribute('aria-label', isHe ? 'סגור' : 'Fermer');
  close.innerHTML = '&#10005;';
  head.appendChild(title);
  head.appendChild(close);
  panel.appendChild(head);

  var list = document.createElement('div');
  list.className = 'mnav-list';
  panel.appendChild(list);

  Array.prototype.forEach.call(nav.children, function(node) {
    if (node.classList && node.classList.contains('nav-dropdown')) {
      var ddLink = node.querySelector('.nav-dd-link');
      var submenu = node.querySelector('.nav-submenu');
      var group = document.createElement('div');
      group.className = 'mnav-group';
      var row = document.createElement('div');
      row.className = 'mnav-grouphead';
      var a = document.createElement('a');
      a.className = 'mnav-item mnav-grouplink';
      a.href = ddLink ? ddLink.getAttribute('href') : '#';
      a.textContent = ddLink ? ddLink.textContent.replace(/\s*[▾▼]\s*$/, '').trim() : '';
      var acc = document.createElement('button');
      acc.className = 'mnav-acc';
      acc.setAttribute('aria-label', a.textContent);
      acc.setAttribute('aria-expanded', 'false');
      acc.innerHTML = '&#9662;';
      row.appendChild(a);
      row.appendChild(acc);
      group.appendChild(row);
      var sub = document.createElement('div');
      sub.className = 'mnav-sub';
      // Some submenus (e.g. the homepage "Rabbins" list) are filled by JS after
      // load, so mirror the live source each time the accordion opens rather
      // than snapshotting an empty list at build time.
      var syncSub = function() {
        var links = submenu ? submenu.querySelectorAll('a') : [];
        if (sub.children.length === links.length) return;
        sub.textContent = '';
        Array.prototype.forEach.call(links, function(sa) {
          var sc = document.createElement('a');
          sc.className = 'mnav-subitem';
          sc.href = sa.getAttribute('href');
          sc.textContent = sa.textContent.trim();
          sub.appendChild(sc);
        });
      };
      syncSub();
      group.appendChild(sub);
      acc.addEventListener('click', function() {
        syncSub();
        var open = group.classList.toggle('open');
        acc.setAttribute('aria-expanded', open ? 'true' : 'false');
      });
      list.appendChild(group);
    } else if (node.tagName === 'A') {
      var c = document.createElement('a');
      c.className = 'mnav-item';
      c.href = node.getAttribute('href');
      c.textContent = node.textContent.trim();
      if (node.classList.contains('active')) c.classList.add('active');
      list.appendChild(c);
    } else if (node.classList && node.classList.contains('lang-btn')) {
      var lb = document.createElement('button');
      lb.className = 'mnav-item mnav-lang';
      lb.textContent = node.textContent.trim();
      lb.addEventListener('click', function() {
        if (typeof window.toggleLang === 'function') window.toggleLang();
      });
      list.appendChild(lb);
    }
  });

  // Language selectors last, behind a separating rule (David, 28/08/2026:
  // they belong to the menu, not to the header banner).
  try { list.appendChild(_mnavLangSection()); } catch (_) {}

  document.body.appendChild(overlay);
  document.body.appendChild(panel);

  function openMenu() {
    panel.classList.add('open');
    overlay.classList.add('open');
    document.body.classList.add('mnav-lock');
    toggle.setAttribute('aria-expanded', 'true');
    close.focus();
  }
  function closeMenu() {
    panel.classList.remove('open');
    overlay.classList.remove('open');
    document.body.classList.remove('mnav-lock');
    toggle.setAttribute('aria-expanded', 'false');
  }
  toggle.addEventListener('click', openMenu);
  close.addEventListener('click', closeMenu);
  overlay.addEventListener('click', closeMenu);
  document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape' && panel.classList.contains('open')) closeMenu();
  });
  list.addEventListener('click', function(e) {
    if (e.target.closest('a.mnav-item, a.mnav-subitem')) closeMenu();
  });
}

(function initMobileNav() {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _buildMobileNav);
  } else {
    _buildMobileNav();
  }
})();

// ─── Header line ("37 rabbins · 32 428 cours · ~24 321h de Torah") ───────────
// SINGLE rule, shared by this auto-loader and by index.html's own boot, so the
// two can never print different numbers for the same page.
//
// `stats.channels` counts channels AND speakers (37 vs 22 channels), so the
// baked figure is kept as-is when no course-language filter is active. Under a
// filter it would be a lie ("37 rabbins · 5 099 cours"), so the ravs who have
// nothing left in that language are dropped — speakers are kept when home.json
// carries no per-language count for them, rather than wrongly hiding a rav.
function homeHeaderStats(home) {
  if (!home) return null;
  var stats = home.stats || {};
  var nEp = courseLangCount(stats, 'episodes');
  var nCh;
  if (window.TTPPrefs.courseLang() === 'all') {
    nCh = stats.channels || 0;
  } else {
    nCh = (home.channels || []).filter(function (ch) {
      return courseLangCount(ch, 'count') > 0;
    }).length + (home.speakers || []).filter(function (sp) {
      return sp.count === undefined || courseLangCount(sp, 'count') > 0;
    }).length;
  }
  return { channels: nCh, episodes: nEp, secs: courseLangCount(stats, 'duration_secs') };
}

// Sum of the real durations of feed entries, for the pages that load the feeds
// themselves. Same rule as total_duration_secs() in generate_channel_pages.py:
// 0 (= no hours shown) when more than 1 % of the durations are missing.
function entriesSecs(entries) {
  var sum = 0, known = 0;
  (entries || []).forEach(function (ep) {
    var v = ep.duration_secs;
    if (typeof v === 'string' && v.indexOf(':') > 0) {
      v = v.split(':').reduce(function (n, p) { return n * 60 + Number(p); }, 0);
    }
    v = Number(v);
    if (isFinite(v) && v > 0) { sum += v; known++; }
  });
  return known && known >= 0.99 * entries.length ? sum : 0;
}

// `secs` = sum of the real durations, computed by the generator (home.json
// stats.duration_secs). Missing = no hours shown, never an estimate.
function headerStatsText(nCh, nEp, secs) {
  var totalH = Math.round((secs || 0) / 3600);
  var lang = window.TTPPrefs.uiLang();
  var hours = !totalH ? '' : ' · ~' + totalH +
    (lang === 'he' ? ' שעות' : (lang === 'en' ? 'h of Torah' : 'h de Torah'));
  return (lang === 'he'
    ? nCh + ' ערוצים · ' + nEp + ' שיעורים'
    : (lang === 'en' ? nCh + ' rabbis · ' + nEp + ' classes'
                     : nCh + ' rabbins · ' + nEp + ' cours')) + hours;
}

// Auto-load header stats if #header-stats exists and isn't already populated.
//
// ⚠️ This used to download `channels.json` + the 22 `feeds/*.entries.json`
// (~33 MB, 23 requests) just to compose ONE line of text — on index.html, the
// most visited page of the site, whose own boot then overwrote that text with
// the very same numbers read from home.json. It now reads the pre-computed
// digest only (~12 KB gzip, and shared with the page's own load, so in practice
// zero extra request on index.html).
//
// Deferred to DOMContentLoaded on purpose: the ~52 generated pages bake their
// own figure from an inline script that runs AFTER this file, so checking at
// parse time saw an empty node and fetched for nothing.
function _loadHeaderStats() {
  var el = document.getElementById('header-stats');
  if (!el || el.textContent.trim()) return;
  fetchHomeJson().then(function (home) {
    var s = homeHeaderStats(home);
    // Generated pages bake their own figure via applyLang(); if they won the
    // race meanwhile, do not overwrite it with the site-wide numbers.
    if (!s || el.textContent.trim()) return;
    el.textContent = headerStatsText(s.channels, s.episodes, s.secs);
  });
}

(function initHeaderStats() {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', _loadHeaderStats);
  } else {
    _loadHeaderStats();
  }
})();

// ─── Persistent bottom player — SINGLE SOURCE for every page ─────────────────
// Before this block the bar existed in three unsynchronised copies (index.html,
// the generated-page template in scripts/generate_channel_pages.py, and a few
// hand-written pages), each with its own CSS. The markup, the CSS and the
// controls now live here only, following the same auto-injection pattern as
// _buildCourseLangSwitch()/_injectCourseLangCSS() above.
//
// Two ways in:
//   • TTPPlayer.load({id,title,channel,art,src})  → plays in the bar's own <audio>
//   • TTPPlayer.attach(audioEl, meta)             → the bar drives an existing
//     <audio> (episode pages), so their resume/speed/GA listeners stay live.
//
// Legacy pages that still ship their own `<div id="player">` are UPGRADED in
// place: the existing #player-audio / #player-title / #player-channel /
// #player-art / #player-close nodes are MOVED into the new layout (never
// recreated), so every listener those pages registered keeps working. Their
// old `#speed-cycle-btn` is kept in the DOM but hidden — the bar owns speed now.
//
// The native `<audio controls>` widget is gone: it looked and behaved
// differently in every browser (Chrome's ⋮ menu vs Safari's AirPlay), ate twice
// the width of the title, and duplicated the speed control.
var TTP_NOW_KEY = 'ttp_now_playing';
var TTP_NOW_MAX_AGE = 7 * 24 * 3600 * 1000;   // a restored bar older than a week is noise

function _ttpFmtTime(s) {
  s = Math.max(0, Math.floor(s || 0));
  var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  var mm = (h > 0 && m < 10) ? '0' + m : String(m);
  return (h > 0 ? h + ':' : '') + mm + ':' + (x < 10 ? '0' : '') + x;
}

// Circular-arrow skip icon with the offset written inside it (±15 / +30).
function _ttpSkipIcon(back, n) {
  var arrow = back ? 'M12 5V2L8 6l4 4V7a5.5 5.5 0 1 1-5.5 5.5'
                   : 'M12 5V2l4 4-4 4V7a5.5 5.5 0 1 0 5.5 5.5';
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
    '<path d="' + arrow + '"/>' +
    '<text x="12" y="16.2" text-anchor="middle" font-size="7.6" font-weight="700" ' +
    'fill="currentColor" stroke="none">' + n + '</text></svg>';
}

window.TTPPlayer = (function () {
  var SPEEDS = [1, 1.25, 1.5, 2];
  var root = null, cur = null, meta = {}, built = false;
  var elTitle, elCh, elArt, elTime, elFill, elSeek, elPlay, elSpeed, elClose;
  var elThumb, elTCur, elTDur, dragP = -1;
  var pendingSeek = 0, restoredPos = 0, lastNowWrite = 0, msBound = null, failed = false;

  function speed() {
    var v = parseFloat(localStorage.getItem('playbackSpeed') || '1');
    return (SPEEDS.indexOf(v) === -1) ? 1 : v;
  }
  // Loading a new sound resets playbackRate to defaultPlaybackRate: set both, or
  // the class plays at 1x while the button still says 1.5x.
  function _applySpeed(audio) {
    var v = speed();
    try { audio.defaultPlaybackRate = v; audio.playbackRate = v; } catch (_) {}
    _renderSpeed();
  }

  function _injectCSS() {
    if (document.getElementById('ttp-player-css')) return;
    var s = document.createElement('style');
    s.id = 'ttp-player-css';
    s.textContent =
      '#player{position:fixed;bottom:0;left:0;right:0;display:block;padding:0;gap:0;' +
        'background:var(--color-inverse-bg, #1a1a2e);color:var(--color-on-inverse, #fff);z-index:200;box-shadow:0 -2px 16px rgba(0,0,0,.28);' +
        'transform:translateY(0);transition:transform .25s ease;font-family:inherit}' +
      '#player.hidden{transform:translateY(110%)}' +
      // Scrubber row: elapsed · track · duration. It used to be a bare 2 px
      // hairline with an 18 px hit strip — invisible and untappable on a phone
      // (reported 01/10/2026). The track is now 4 px with a thumb, and the
      // touch target is 44 px tall (the ::before overhangs the 28 px row).
      '.ttp-seekrow{display:flex;align-items:center;gap:10px;padding:2px 12px 0;height:28px;' +
        'font-size:.72rem;color:#c4c4d6;font-variant-numeric:tabular-nums}' +
      '.ttp-tcur,.ttp-tdur{flex:0 0 auto;min-width:2.6em;direction:ltr;unicode-bidi:isolate;white-space:nowrap}' +
      '.ttp-tdur{text-align:end}' +
      '#player-seek{position:relative;flex:1 1 auto;align-self:stretch;cursor:pointer;' +
        'touch-action:none;outline:none;-webkit-tap-highlight-color:transparent;' +
        '-webkit-user-select:none;user-select:none}' +
      '#player-seek::before{content:"";position:absolute;left:-6px;right:-6px;top:-8px;bottom:-8px}' +
      '.ttp-track{position:absolute;left:0;right:0;top:50%;height:4px;margin-top:-2px;border-radius:2px;' +
        'background:rgba(255,255,255,.2);overflow:hidden;pointer-events:none}' +
      '#player-bar-fill{height:100%;width:0;background:var(--color-accent, #e87722);pointer-events:none}' +
      '.ttp-thumb{position:absolute;top:50%;width:14px;height:14px;margin:-7px -7px 0;border-radius:50%;' +
        'background:var(--color-accent, #e87722);box-shadow:0 0 0 3px rgba(232,119,34,.25);pointer-events:none;' +
        'transition:transform .12s}' +
      '#player-seek.is-dragging .ttp-thumb{transform:scale(1.3)}' +
      '#player-seek:focus-visible .ttp-track{box-shadow:0 0 0 2px var(--color-accent, #e87722)}' +
      // The caption under the title only carries "Reprendre à mm:ss" now; the
      // live time sits in the scrubber row.
      '#player-time{display:none}' +
      '#player.ttp-restored #player-time,#player.ttp-failed #player-time{display:inline}' +
      '.ttp-pbody{display:flex;align-items:center;gap:10px;flex-wrap:nowrap;' +
        'padding:7px 12px;padding-bottom:calc(7px + env(safe-area-inset-bottom,0px))}' +
      '#player-art{width:42px;height:42px;border-radius:6px;object-fit:cover;background:var(--color-text-secondary, #333);' +
        'flex:0 0 auto;display:block}' +
      // The title takes what is left — the controls no longer get twice its width.
      '#player-info{flex:1 1 auto;min-width:0}' +
      '#player-title{font-size:.82rem;font-weight:600;line-height:1.25;white-space:normal;' +
        'display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;' +
        'text-overflow:clip}' +
      '#player-sub{display:flex;align-items:center;gap:6px;margin-top:2px;font-size:.68rem;' +
        'color:#a3a3bb;line-height:1.3;min-width:0}' +
      '#player-channel{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}' +
      '#player-time{flex:0 0 auto;font-variant-numeric:tabular-nums;white-space:nowrap}' +
      '#player-audio{display:none!important}' +
      '#player #speed-cycle-btn{display:none!important}' +   // legacy duplicate, kept for old page JS
      '.ttp-ctrls{display:flex;align-items:center;gap:1px;flex:0 0 auto}' +
      '.ttp-btn{display:inline-flex;align-items:center;justify-content:center;background:none;' +
        'border:none;color:rgba(255,255,255,.82);font-family:inherit;cursor:pointer;padding:0;' +
        'height:44px;border-radius:10px;-webkit-tap-highlight-color:transparent;' +
        'transition:background .12s,color .12s}' +
      '.ttp-btn:hover{background:var(--color-inverse-hover, rgba(255,255,255,.1));color:var(--color-on-inverse, #fff)}' +
      '.ttp-btn:focus-visible{outline:2px solid var(--color-accent, #e87722);outline-offset:-2px}' +
      '.ttp-skip{width:38px}.ttp-skip svg{width:22px;height:22px;display:block}' +
      '#ttp-speed-btn{width:42px;font-size:.72rem;font-weight:700;letter-spacing:.01em}' +
      '#ttp-speed-btn.active{color:var(--color-accent, #e87722)}' +
      '#player-close{width:34px;font-size:1.05rem;line-height:1;color:#8a8aa5}' +
      '#player-close:hover{color:var(--color-on-inverse, #fff)}' +
      // Round, high-contrast play/pause — the one control everybody looks for.
      '#ttp-play-btn{width:46px;height:46px;border-radius:50%;background:var(--color-accent, #e87722);color:var(--color-on-accent, #fff);' +
        'flex:0 0 auto;margin:0 2px}' +
      '#ttp-play-btn:hover{background:#f2872f;color:var(--color-on-accent, #fff)}' +
      '#ttp-play-btn svg{width:15px;height:15px;display:block;margin-inline-start:1px}' +
      '#ttp-play-btn.is-playing svg{margin-inline-start:0}' +
      // 414 px and below: the artwork is the first thing that can go.
      '@media(max-width:480px){#player-art{display:none}.ttp-pbody{gap:8px;padding-left:10px;padding-right:8px}}' +
      '@media(max-width:360px){.ttp-skip{width:34px}#ttp-speed-btn{width:38px}#player-close{width:30px}}';
    document.head.appendChild(s);
  }

  // Reuse a legacy node when the page shipped one, otherwise create it.
  function _slot(id, tag, cls) {
    var el = document.getElementById(id);
    if (!el) { el = document.createElement(tag); el.id = id; }
    if (cls) el.className = cls;
    return el;
  }

  function ensure() {
    if (built) return root;
    built = true;
    _injectCSS();
    root = document.getElementById('player');
    var isNew = !root;
    if (isNew) {
      root = document.createElement('div');
      root.id = 'player';
      root.className = 'hidden';
    }
    root.setAttribute('role', 'region');
    root.setAttribute('aria-label', _t3('Lecteur', 'Player', 'נגן'));

    elSeek = _slot('player-seek', 'div');
    elSeek.setAttribute('role', 'slider');
    elSeek.setAttribute('tabindex', '0');
    elSeek.setAttribute('aria-label', _t3('Progression du cours', 'Class progress', 'התקדמות השיעור'));
    elSeek.setAttribute('aria-valuemin', '0');
    elSeek.setAttribute('aria-valuemax', '100');
    elSeek.setAttribute('aria-valuenow', '0');
    elFill = _slot('player-bar-fill', 'div');
    var track = document.createElement('div');
    track.className = 'ttp-track';
    track.appendChild(elFill);
    elThumb = document.createElement('div');
    elThumb.className = 'ttp-thumb';
    elSeek.textContent = '';
    elSeek.appendChild(track);
    elSeek.appendChild(elThumb);
    elTCur = document.createElement('span');
    elTCur.className = 'ttp-tcur';
    elTCur.textContent = '0:00';
    elTDur = document.createElement('span');
    elTDur.className = 'ttp-tdur';
    elTDur.textContent = '--:--';
    var seekRow = document.createElement('div');
    seekRow.className = 'ttp-seekrow';
    seekRow.appendChild(elTCur);
    seekRow.appendChild(elSeek);
    seekRow.appendChild(elTDur);

    var body = document.createElement('div');
    body.className = 'ttp-pbody';

    elArt = _slot('player-art', 'img');
    elArt.setAttribute('alt', '');
    // No `src=""` placeholder: an empty src makes the browser re-request the page.
    if (!elArt.getAttribute('src')) elArt.style.visibility = 'hidden';
    elTitle = _slot('player-title', 'div');
    elCh = _slot('player-channel', 'span');
    elTime = _slot('player-time', 'span');
    var sub = document.createElement('div');
    sub.id = 'player-sub';
    sub.appendChild(elCh);
    sub.appendChild(elTime);
    var info = _slot('player-info', 'div');
    info.textContent = '';
    info.appendChild(elTitle);
    info.appendChild(sub);

    var back = document.createElement('button');
    back.type = 'button'; back.id = 'ttp-back-btn'; back.className = 'ttp-btn ttp-skip';
    back.innerHTML = _ttpSkipIcon(true, 15);
    var fwd = document.createElement('button');
    fwd.type = 'button'; fwd.id = 'ttp-fwd-btn'; fwd.className = 'ttp-btn ttp-skip';
    fwd.innerHTML = _ttpSkipIcon(false, 30);
    elPlay = document.createElement('button');
    elPlay.type = 'button'; elPlay.id = 'ttp-play-btn'; elPlay.className = 'ttp-btn';
    elPlay.innerHTML = playIcon();
    elSpeed = document.createElement('button');
    elSpeed.type = 'button'; elSpeed.id = 'ttp-speed-btn'; elSpeed.className = 'ttp-btn';
    elClose = _slot('player-close', 'button', 'ttp-btn');
    elClose.type = 'button';
    elClose.textContent = '✕';

    // aria-label on every control (a title= tooltip never shows on a phone).
    back.setAttribute('aria-label', _t3('Reculer de 15 secondes', 'Back 15 seconds', 'אחורה 15 שניות'));
    fwd.setAttribute('aria-label', _t3('Avancer de 30 secondes', 'Forward 30 seconds', 'קדימה 30 שניות'));
    elSpeed.setAttribute('aria-label', _t3('Vitesse de lecture', 'Playback speed', 'מהירות השמעה'));
    elClose.setAttribute('aria-label', _t3('Fermer le lecteur', 'Close the player', 'סגירת הנגן'));
    back.title = back.getAttribute('aria-label');
    fwd.title = fwd.getAttribute('aria-label');
    elSpeed.title = elSpeed.getAttribute('aria-label');
    elClose.title = elClose.getAttribute('aria-label');

    var ctrls = document.createElement('div');
    ctrls.className = 'ttp-ctrls';
    ctrls.appendChild(back);
    ctrls.appendChild(elPlay);
    ctrls.appendChild(fwd);
    ctrls.appendChild(elSpeed);
    ctrls.appendChild(elClose);

    body.appendChild(elArt);
    body.appendChild(info);
    body.appendChild(ctrls);

    // The bar's own <audio>, unless the page already shipped one (legacy pages
    // hold a live reference to it, so it must be moved and never rebuilt).
    var ownAudio = document.getElementById('player-audio');
    if (!ownAudio) {
      ownAudio = document.createElement('audio');
      ownAudio.id = 'player-audio';
      ownAudio.preload = 'none';
    }
    ownAudio.removeAttribute('controls');

    var legacySpeed = document.getElementById('speed-cycle-btn');

    root.textContent = '';
    root.appendChild(seekRow);
    root.appendChild(body);
    root.appendChild(ownAudio);
    if (legacySpeed) root.appendChild(legacySpeed);   // kept alive, hidden by CSS
    if (isNew) document.body.appendChild(root);

    // ── wiring ───────────────────────────────────────────────────────────────
    elPlay.addEventListener('click', function () {
      if (!cur) return;
      if (cur.paused) _start(cur); else cur.pause();
    });
    back.addEventListener('click', function () { skip(-15); });
    fwd.addEventListener('click', function () { skip(30); });
    elSpeed.addEventListener('click', function () {
      var i = SPEEDS.indexOf(speed());
      setSpeed(SPEEDS[(i + 1) % SPEEDS.length]);
    });
    elClose.addEventListener('click', function () {
      if (cur) cur.pause();
      hide();
    });
    // Drag = preview only (thumb + elapsed time follow the finger); the audio
    // seeks once, on release. Seeking on every pointermove fired a burst of
    // range requests and made the thumb fight `timeupdate` under the finger.
    function posAt(clientX) {
      var r = elSeek.getBoundingClientRect();
      var p = (clientX - r.left) / (r.width || 1);
      if (_isRtl()) p = 1 - p;
      return Math.min(1, Math.max(0, p));
    }
    function hasDur() { return !!(cur && isFinite(cur.duration) && cur.duration > 0); }
    function commit(p) {
      if (!hasDur()) return;
      _armResume();
      pendingSeek = 0;
      _userSeek(Math.min(cur.duration, Math.max(0, p * cur.duration)));
    }
    function endDrag(apply) {
      if (dragP < 0) return;
      var p = dragP;
      dragP = -1;
      elSeek.classList.remove('is-dragging');
      if (apply) commit(p);
      _renderTime();
    }
    elSeek.addEventListener('pointerdown', function (e) {
      if (e.button != null && e.button > 0) return;   // right/middle click
      if (!hasDur()) return;
      dragP = posAt(e.clientX);
      elSeek.classList.add('is-dragging');
      try { elSeek.setPointerCapture(e.pointerId); } catch (_) {}
      _renderTime();
      e.preventDefault();
    });
    elSeek.addEventListener('pointermove', function (e) {
      if (dragP < 0) return;
      dragP = posAt(e.clientX);
      _renderTime();
    });
    elSeek.addEventListener('pointerup', function () { endDrag(true); });
    elSeek.addEventListener('pointercancel', function () { endDrag(true); });
    elSeek.addEventListener('lostpointercapture', function () { endDrag(true); });
    elSeek.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight') { skip(15); e.preventDefault(); }
      else if (e.key === 'ArrowLeft') { skip(-15); e.preventDefault(); }
    });

    // Legacy pages toggle `#player.hidden` themselves — watch the class so the
    // body padding stays correct whoever showed or hid the bar.
    try {
      new MutationObserver(_syncPad).observe(root, { attributes: true, attributeFilter: ['class'] });
    } catch (_) {}
    window.addEventListener('resize', _syncPad);

    bind(ownAudio);
    _renderSpeed();
    _restore();
    return root;
  }

  // ── GA4 listening events — SINGLE emitter for every page ─────────────────
  // scripts/stats_core.py counts site plays from GA4 `audio_play` /
  // `audio_complete` with the event-scoped custom dimensions `rav` and
  // `ep_title` (stats_sources.parse_ga_ep_rows). Emitting from the bar covers
  // every way a class is played (rav pages, episode pages, home, paracha,
  // legacy pages driving #player-audio) instead of one page template only.
  // Deduplicated per episode and per page load.
  var gaPlayed = {}, gaCompleted = {};
  function _absUrl(u) {
    try { return new URL(u, location.href).href; } catch (_) { return u || ''; }
  }
  function _gaInfo(audio) {
    var src = audio.currentSrc || audio.src || '';
    // Legacy pages play through their own code and never call load(): a meta
    // left over from a restored bar would then describe another class.
    var m = (meta.src && src && _absUrl(meta.src) !== _absUrl(src)) ? {} : meta;
    return {
      key: m.id || src,
      rav: m.channel || (elCh ? elCh.textContent : '') || '',
      ep_title: m.title || (elTitle ? elTitle.textContent : '') || ''
    };
  }
  function _gaSend(name, info) {
    try {
      if (typeof gtag === 'function') gtag('event', name, { rav: info.rav, ep_title: info.ep_title });
    } catch (_) {}
  }
  function _gaPlay(audio) {
    var info = _gaInfo(audio);
    if (!info.key || gaPlayed[info.key]) return;
    gaPlayed[info.key] = true;
    _gaSend('audio_play', info);
  }
  function _gaComplete(audio, force) {
    var d = audio.duration;
    if (!force && !(isFinite(d) && d > 0 && audio.currentTime / d >= 0.9)) return;
    var info = _gaInfo(audio);
    if (!info.key || gaCompleted[info.key]) return;
    gaCompleted[info.key] = true;
    _gaSend('audio_complete', info);
  }

  // ── Resume position ──────────────────────────────────────────────────────
  // SINGLE rule for every page: a sound that starts at 0 goes back to the saved
  // position of its class, once. After that only the listener moves it, so
  // dragging back to the beginning is never undone.
  function _planResume(audio, position) {
    audio._ttpSeen = audio.currentSrc || audio.src;
    pendingSeek = 0;
    var saved = (position != null) ? position : getResumePosition(meta.id);
    if (!(saved > 5) || audio.currentTime >= 1) return;
    pendingSeek = saved;
    if (audio.readyState >= 1) _applySeek(audio);
  }

  function _applySeek(audio) {
    var t = pendingSeek, d = audio.duration;
    pendingSeek = 0;
    if (!(t > 0)) return;
    if (tooLateToResume(t, d)) { _dropPosition(); return; }      // start over
    if (isFinite(d) && d > 0) {
      // Already counted when 90 % was first crossed: resuming is no new completion.
      if (t / d >= 0.9) gaCompleted[_gaInfo(audio).key] = true;
    }
    try { audio.currentTime = t; } catch (_) {}
  }

  // Page of the class: given by the caller, or found from the row it was
  // started from (every list links its episode page). Looked up once per sound.
  function _pageUrl(audio) {
    if (meta.url) return meta.url;
    if (audio.id === 'ep-audio') return location.pathname;
    if (audio._ttpUrlFor !== meta.id) {
      audio._ttpUrlFor = meta.id;
      var k = window.TTPListened.keysForAudio(audio).filter(function (x) { return x.indexOf('u:') === 0; })[0];
      audio._ttpUrl = k ? '/' + k.slice(2) : '';
    }
    return audio._ttpUrl;
  }

  var lastNote = 0;
  function _note(force) {
    if (!cur || !meta.id || cur.ended || cur.error || pendingSeek > 0 || cur.currentTime <= 5) return;
    var now = Date.now();
    if (!force && now - lastNote < 5000) return;
    lastNote = now;
    window.TTPHistory.note({
      id: meta.id, title: meta.title, ch: meta.channel, url: _pageUrl(cur),
      art: meta.art, pos: cur.currentTime, dur: cur.duration
    });
  }

  function _dropPosition() {
    if (meta.id) { try { localStorage.removeItem('resume_' + meta.id); } catch (_) {} }
  }

  // A move made by the listener. Back to the beginning = start over for good.
  function _userSeek(t) {
    elsewhere = null;
    if (t <= 5) { _dropPosition(); _clearNow(); window.TTPHistory.drop(meta.id); }
    // Still loading: the move replaces the position the sound was going to.
    if (pendingSeek > 0) { pendingSeek = t > 5 ? t : 0; return; }
    try { cur.currentTime = t; } catch (_) {}
  }

  // "Depuis le début": the saved position must not come back.
  function forgetPosition(audio, id) {
    try { localStorage.removeItem('resume_' + id); } catch (_) {}
    audio._ttpSeen = audio.currentSrc || audio.src;
    try { audio.currentTime = 0; } catch (_) {}
  }

  // Older pages (Derniers cours, Daf Hayomi, Thèmes...) set #player-audio.src
  // themselves. Without this, `meta` kept describing the class of the restored
  // bar, whose saved position was then overwritten by another class.
  function _adopt(audio, reloaded) {
    var src = audio.currentSrc || audio.src || '';
    if (audio.id !== 'player-audio' || !src) return;
    if (meta.src && _absUrl(meta.src) === _absUrl(src)) {
      // Closed then started again from the same button: the page loads the same
      // sound anew, at 0.
      if (reloaded && !(restoredPos > 0 || pendingSeek > 0)) _planResume(audio);
      return;
    }
    var L = window.TTPListened;
    meta = {
      id: (L && L.idForAudio(src)) || '',
      title: elTitle ? elTitle.textContent : '',
      channel: elCh ? elCh.textContent : '',
      art: elArt ? (elArt.getAttribute('src') || '') : '',
      src: src
    };
    restoredPos = 0;
    lastNote = 0;
    _setFailed(false);
    _planResume(audio);
  }

  // play(), after a failed load too: the element stays in error until load().
  function _start(audio) {
    if (audio.error) {
      restoredPos = restoredPos || getResumePosition(meta.id);
      audio.load();
    }
    _setFailed(false);
    _armResume();
    var p = audio.play();
    if (p && p.catch) p.catch(function () { _renderPlay(); });
  }

  function _setFailed(on) {
    failed = on;
    if (root) root.classList.toggle('ttp-failed', on);
  }

  // One class at a time, across tabs too.
  var tabs = null;
  try {
    tabs = new BroadcastChannel('ttp-player');
    tabs.onmessage = function () { if (cur && !cur.paused) cur.pause(); };
  } catch (_) {}

  // The same class moved on in another tab while this one was paused: go on from
  // there instead of writing the old position over it.
  var elsewhere = null;
  window.addEventListener('storage', function (e) {
    if (!cur || !cur.paused || !meta.id || e.key !== 'resume_' + meta.id) return;
    var pos = parseInt(e.newValue, 10) || 0;
    if (!(pos > 5)) return;
    if (restoredPos > 0) { restoredPos = pos; _renderPlay(); _renderTime(); }
    else elsewhere = { id: meta.id, pos: pos };
  });
  // After a failed load the pages' own buttons only call play(), which a broken
  // element refuses: ask for the sound again just before they do.
  document.addEventListener('click', function (e) {
    if (!failed || !cur || !cur.error || !e.target.closest) return;
    if (!e.target.closest('.play-btn, .wk-play, [data-play], [data-splay], .recent-card')) return;
    cur.load();
    _setFailed(false);
  }, true);

  // Bind the bar to whichever <audio> is actually playing on this page.
  function bind(audio) {
    if (!audio || cur === audio) return;
    if (cur && !cur.paused) cur.pause();      // never two sounds at once
    // Left before it could go to its saved position: to be done when it comes back.
    if (cur && pendingSeek > 0) { cur._ttpSeen = ''; pendingSeek = 0; }
    cur = audio;
    _applySpeed(audio);
    _bindMediaSession(audio);
    if (!audio._ttpBound) { audio._ttpBound = true; _listen(audio); }
    _renderPlay();
    _renderTime();
  }

  function _listen(audio) {
    function on(ev, fn) {
      audio.addEventListener(ev, function () { if (cur === audio) fn(); });
    }
    on('loadstart', function () { _adopt(audio, true); });
    on('play', function () {
      _adopt(audio);
      _armResume();
      if (elsewhere && elsewhere.id === meta.id && !(pendingSeek > 0)) {
        pendingSeek = elsewhere.pos;
        if (audio.readyState >= 1) _applySeek(audio);
      }
      elsewhere = null;
      _applySpeed(audio);
      if (tabs) { try { tabs.postMessage('play'); } catch (_) {} }
    });
    ['play', 'playing', 'pause', 'ended'].forEach(function (ev) { on(ev, _renderPlay); });
    on('playing', function () { _setFailed(false); _gaPlay(audio); });
    on('loadedmetadata', function () {
      _applySpeed(audio);
      _applySeek(audio);
      _renderTime();
    });
    on('durationchange', _renderTime);
    on('timeupdate', function () {
      _gaComplete(audio, false);
      if (audio.currentTime > 0) restoredPos = 0;
      _renderTime();
      if (pendingSeek > 0) return;            // still on its way to the saved position
      if (meta.id && audio.currentTime > 5) {
        try { localStorage.setItem('resume_' + meta.id, Math.floor(audio.currentTime)); } catch (_) {}
      }
      if (!audio.paused) played = true;
      _persistNow();
      _note(false);
    });
    on('pause', _leave);
    on('ended', function () {
      _gaComplete(audio, true);
      restoredPos = 0;
      _dropPosition();
      window.TTPHistory.drop(meta.id);
      _clearNow();
    });
    // Missing file or lost network: say so, and leave every button on "play".
    // The saved position is kept; the next tap loads the sound again.
    on('error', function () {
      _setFailed(true);
      audio.pause();
      _renderPlay();
      _renderTime();
    });
  }

  function skip(d) {
    if (!cur) return;
    // Nothing loaded yet, so currentTime is 0: count from the announced position.
    var from = restoredPos || pendingSeek;
    if (from > 0) {
      var to = Math.max(0, from + d), waiting = restoredPos > 0;
      restoredPos = 0;
      if (waiting && to > 5) restoredPos = to; else _userSeek(to);
      _renderPlay();
      _renderTime();
      return;
    }
    var max = isFinite(cur.duration) && cur.duration > 0 ? cur.duration : Infinity;
    _userSeek(Math.min(max, Math.max(0, cur.currentTime + d)));
  }

  // A bar restored from `ttp_now_playing` has not loaded its audio yet: the
  // first play/skip must land on the saved position.
  function _armResume() {
    if (!(restoredPos > 0) || !cur) return;
    var p = restoredPos;
    restoredPos = 0;
    _planResume(cur, p);
  }

  function setSpeed(v) {
    if (SPEEDS.indexOf(v) === -1) v = 1;
    try { localStorage.setItem('playbackSpeed', v); } catch (_) {}
    if (cur) _applySpeed(cur);
    // Episode pages also carry a `.speed-bar`; keep it in sync so there is only
    // ever one truth for the speed.
    document.querySelectorAll('.speed-btn[data-speed]').forEach(function (b) {
      b.classList.toggle('active', parseFloat(b.dataset.speed) === v);
    });
    document.querySelectorAll('.ep-audio, #ep-audio').forEach(function (a) { a.playbackRate = v; });
    _renderSpeed();
    return v;
  }

  function _renderSpeed() {
    if (!elSpeed) return;
    var v = speed();
    elSpeed.textContent = v + '×';
    elSpeed.classList.toggle('active', v !== 1);
  }

  function _renderPlay() {
    if (!elPlay) return;
    var playing = cur && !cur.paused && !cur.ended;
    elPlay.innerHTML = playing ? pauseIcon() : playIcon();
    elPlay.classList.toggle('is-playing', !!playing);
    var lbl = playing ? _t3('Pause', 'Pause', 'השהיה')
      : (restoredPos > 0
          ? _t3('Reprendre à ', 'Resume at ', 'המשך מ-') + _ttpFmtTime(restoredPos)
          : _t3('Lecture', 'Play', 'נגן'));
    elPlay.setAttribute('aria-label', lbl);
    elPlay.title = lbl;
  }

  function _isRtl() {
    var d = document.documentElement.getAttribute('dir') || document.dir || '';
    return d.toLowerCase() === 'rtl';
  }

  function _renderTime() {
    if (!elTime) return;
    if (failed) {
      elTime.textContent = _t3('Lecture impossible pour le moment', 'Cannot play right now', 'לא ניתן להשמיע כרגע');
      return;
    }
    if (root) root.classList.toggle('ttp-restored', restoredPos > 0);
    if (restoredPos > 0) {
      elTime.textContent = _t3('Reprendre à ', 'Resume at ', 'המשך מ-') + _ttpFmtTime(restoredPos);
      if (elTCur) elTCur.textContent = _ttpFmtTime(restoredPos);
      if (elTDur) elTDur.textContent = '--:--';
      _setFill(0);
      return;
    }
    if (!cur) return;
    var d = isFinite(cur.duration) ? cur.duration : 0;
    var t = (dragP >= 0 && d > 0) ? dragP * d : cur.currentTime;
    elTime.textContent = _ttpFmtTime(t) + (d > 0 ? ' / ' + _ttpFmtTime(d) : '');
    if (elTCur) elTCur.textContent = _ttpFmtTime(t);
    if (elTDur) elTDur.textContent = d > 0 ? _ttpFmtTime(d) : '--:--';
    _setFill(d > 0 ? (t / d) : 0);
    if (elSeek) {
      elSeek.setAttribute('aria-valuetext', _ttpFmtTime(t) + (d > 0 ? ' / ' + _ttpFmtTime(d) : ''));
      elSeek.setAttribute('aria-disabled', d > 0 ? 'false' : 'true');
    }
  }

  function _setFill(p) {
    p = Math.min(1, Math.max(0, p || 0));
    var pct = (p * 100).toFixed(2) + '%';
    if (elFill) elFill.style.width = pct;
    if (elThumb) {
      // The fill is a block inside the track, so it already grows from the
      // inline-start side; the thumb is absolutely positioned and must follow.
      if (_isRtl()) { elThumb.style.left = ''; elThumb.style.right = pct; }
      else { elThumb.style.right = ''; elThumb.style.left = pct; }
    }
    if (elSeek) elSeek.setAttribute('aria-valuenow', String(Math.round(p * 100)));
  }

  // The bar used to sit on top of the last list item (and, on an iPhone, under
  // the gesture bar): reserve its height at the bottom of the page.
  function _syncPad() {
    if (!root) return;
    var on = !root.classList.contains('hidden');
    document.body.style.paddingBottom = on ? (root.offsetHeight + 'px') : '';
  }

  function show() { ensure(); root.classList.remove('hidden'); _syncPad(); }
  function hide() {
    if (!root) return;
    root.classList.add('hidden');
    _syncPad();
    _clearNow();
  }

  // ── "what was playing" memory ────────────────────────────────────────────
  // Multi-page site: navigating ALWAYS stops the sound (no SPA, no shared audio
  // context). What survives is the STATE — the bar comes back paused on the next
  // page with an explicit "Reprendre à mm:ss". It is not continuous playback.
  function _persistNow(force) {
    if (!cur || cur.currentTime <= 5) return;
    var now = Date.now();
    if (!force && now - lastNowWrite < 4000) return;
    lastNowWrite = now;
    // Pages that drive the bar through their own legacy code never call load(),
    // so fall back to what the bar is actually displaying.
    var src = meta.src || cur.currentSrc || cur.src || '';
    if (!src) return;
    try {
      localStorage.setItem(TTP_NOW_KEY, JSON.stringify({
        id: meta.id || src,
        title: meta.title || (elTitle ? elTitle.textContent : ''),
        ch: meta.channel || (elCh ? elCh.textContent : ''),
        art: meta.art || (elArt ? (elArt.getAttribute('src') || '') : ''),
        url: _pageUrl(cur), src: src, pos: Math.floor(cur.currentTime), t: now
      }));
    } catch (_) {}
  }
  function _clearNow() { try { localStorage.removeItem(TTP_NOW_KEY); } catch (_) {} }
  // Pausing or leaving the page: do not lose the last seconds to the write throttle.
  // Only what was heard since the last time: a tab paused long ago must not take
  // the place of the class played since in another one.
  var played = false;
  function _leave() {
    if (!played || !cur || cur.ended || cur.error || restoredPos > 0 || pendingSeek > 0 ||
        !root || root.classList.contains('hidden')) return;
    played = false;
    _persistNow(true);
    _note(true);
  }
  window.addEventListener('pagehide', _leave);

  function _restore() {
    var rec = null;
    try { rec = JSON.parse(localStorage.getItem(TTP_NOW_KEY) || 'null'); } catch (_) {}
    if (!rec || !rec.src || !rec.id) return;
    if (!rec.t || (Date.now() - rec.t) > TTP_NOW_MAX_AGE) { _clearNow(); return; }
    if (cur && (cur.src || cur.currentSrc)) return;   // the page already loaded something
    meta = _cleanMeta({ id: rec.id, title: rec.title, channel: rec.ch, art: rec.art, url: rec.url, src: rec.src });
    // Written on every tick, by any tab: fresher than the bar's own record.
    restoredPos = getResumePosition(rec.id) || rec.pos || 0;
    _paint();
    cur.preload = 'none';         // restoring costs no request until the user hits play
    cur.src = rec.src;
    show();
    _renderPlay();
    _renderTime();
  }

  function _cleanMeta(m) {
    var c = Object.assign({}, m || {});
    if (c.title) c.title = decodeEntities(c.title);
    if (c.channel) c.channel = decodeEntities(c.channel);
    return c;
  }

  function _paint() {
    if (elTitle) elTitle.textContent = meta.title || '';
    if (elCh) elCh.textContent = meta.channel || '';
    if (elArt) {
      if (meta.art) { elArt.src = meta.art; elArt.style.visibility = ''; }
      else { elArt.removeAttribute('src'); elArt.style.visibility = 'hidden'; }
    }
  }

  // ── Media Session — follows the element actually in use ───────────────────
  // It used to hard-target #player-audio, so it was dead on episode pages.
  function _bindMediaSession(audio) {
    if (!('mediaSession' in navigator) || !audio || msBound === audio) return;
    msBound = audio;
    var ms = navigator.mediaSession;
    function set(action, fn) { try { ms.setActionHandler(action, fn); } catch (_) {} }
    set('play', function () { _start(audio); });
    set('pause', function () { audio.pause(); });
    set('seekbackward', function (d) { skip(-((d && d.seekOffset) || 15)); });
    set('seekforward', function (d) { skip((d && d.seekOffset) || 30); });
    set('seekto', function (d) { if (d && d.seekTime != null) _userSeek(d.seekTime); });
    if (audio._ttpSession) return;      // bound before: its listeners are still there
    audio._ttpSession = true;
    function update() {
      try {
        ms.metadata = new MediaMetadata({
          title: (meta.title || (elTitle && elTitle.textContent) || 'The Torah Podcast'),
          artist: (meta.channel || (elCh && elCh.textContent) || 'The Torah Podcast'),
          album: 'The Torah Podcast',
          artwork: [
            { src: meta.art || (elArt && elArt.getAttribute('src')) || '/favicon.png', sizes: '512x512', type: 'image/png' },
            { src: '/favicon.png', sizes: '1024x1024', type: 'image/png' }
          ]
        });
      } catch (_) {}
    }
    audio.addEventListener('play', function () { update(); try { ms.playbackState = 'playing'; } catch (_) {} });
    audio.addEventListener('playing', function () { update(); try { ms.playbackState = 'playing'; } catch (_) {} });
    audio.addEventListener('loadedmetadata', update);
    audio.addEventListener('pause', function () { try { ms.playbackState = 'paused'; } catch (_) {} });
    audio.addEventListener('timeupdate', function () {
      if (cur !== audio || !('setPositionState' in ms)) return;
      if (!isFinite(audio.duration) || audio.duration <= 0) return;
      try {
        ms.setPositionState({
          duration: audio.duration,
          playbackRate: audio.playbackRate || 1,
          position: Math.min(audio.currentTime, audio.duration)
        });
      } catch (_) {}
    });
  }

  // ── public API ───────────────────────────────────────────────────────────
  // load(): plays `m.src` in the bar's own <audio>.
  //   m = { id, title, channel, art, src, url, position }
  function load(m) {
    ensure();
    var own = document.getElementById('player-audio');
    _note(true);              // the class being left, before `meta` changes
    lastNote = 0;
    bind(own);
    // Same class, already started in the bar: go on from there. A bar restored but
    // not started yet counts as new, so that it goes back to its saved position
    // (attach() may have cleared restoredPos since: only a loaded sound counts).
    var started = own.readyState > 0 && !(restoredPos > 0) && !own.error;
    meta = _cleanMeta(m);
    restoredPos = 0;
    _paint();
    if (meta.src && !(started && _absUrl(meta.src) === own.src)) {
      own.preload = 'metadata';
      own.src = meta.src;
      _planResume(own, meta.position);
    }
    _applySpeed(own);
    show();
    _start(own);
    _renderTime();
    _renderPlay();
    return own;
  }

  // attach(): the bar drives an <audio> that already lives in the page
  // (episode pages), so their own listeners keep running untouched.
  function attach(audioEl, m) {
    ensure();
    if (cur !== audioEl) { _note(true); lastNote = 0; }
    bind(audioEl);
    meta = _cleanMeta(m);
    restoredPos = 0;
    _paint();
    // Attached from the page's own 'play' handler (resume banner, keyboard):
    // the bar's 'playing' listener may come too late for this start.
    if (!audioEl.paused) _gaPlay(audioEl);
    // The main button of an episode page used to start at 0 and overwrite the
    // saved position 5 seconds later.
    if (audioEl._ttpSeen !== (audioEl.currentSrc || audioEl.src)) _planResume(audioEl);
    _applySpeed(audioEl);
    show();
    _renderTime();
    _renderPlay();
    return audioEl;
  }

  function toggle(audioEl, m) {
    ensure();
    if (cur === audioEl && !audioEl.paused) { audioEl.pause(); return false; }
    attach(audioEl, m);
    _start(audioEl);
    return true;
  }

  return {
    ensure: ensure, load: load, attach: attach, toggle: toggle, forgetPosition: forgetPosition,
    show: show, hide: hide, skip: skip,
    setSpeed: setSpeed, speed: speed,
    audio: function () { return cur; },
    el: function () { return root; },
    meta: function () { return meta; },
    isPlaying: function () { return !!(cur && !cur.paused && !cur.ended); }
  };
})();

// ─── Listening history ("Reprendre l'écoute") ────────────────────────────────
// `resume_<id>` holds a position and nothing else, so a class could only be
// listed when it was also a favourite. This keeps what is needed to show it:
// { id, title, ch, url, art, pos, dur, t }, newest first, on this device only.
// Positions saved before this existed are left untouched.
window.TTPHistory = (function () {
  var KEY = 'ttp_history', MAX = 50;

  // Site path only: this value ends up in a link.
  function path(u) {
    if (!u) return '';
    try {
      var x = new URL(u, location.origin + '/');
      return (x.origin === location.origin || x.hostname === 'thetorahpodcast.net') ? x.pathname : '';
    } catch (_) { return ''; }
  }
  function read() {
    var v = null;
    try { v = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (_) {}
    if (!Array.isArray(v)) return [];
    var seen = {};
    return v.filter(function (e) {
      if (!e || typeof e.id !== 'string' || !e.id || typeof e.title !== 'string' || !e.title) return false;
      if (seen['$' + e.id]) return false;
      return (seen['$' + e.id] = true);
    });
  }
  // Storage full: keep the newest half rather than nothing.
  function write(list) {
    list = list.slice(0, MAX);
    for (;;) {
      try { localStorage.setItem(KEY, JSON.stringify(list)); return; } catch (_) {}
      if (list.length < 2) return;
      list = list.slice(0, Math.floor(list.length / 2));
    }
  }
  function note(e) {
    if (!e || !e.id || !e.title) return;
    var list = read(), old = {};
    list = list.filter(function (x) { if (x.id !== e.id) return true; old = x; return false; });
    list.unshift({
      id: e.id, title: e.title, ch: e.ch || old.ch || '',
      url: path(e.url) || path(old.url), art: e.art || old.art || '',
      pos: Math.floor(e.pos || 0), dur: Math.floor(isFinite(e.dur) ? e.dur : 0) || old.dur || 0,
      t: Date.now()
    });
    write(list);
  }
  function drop(id) {
    var list = read(), rest = list.filter(function (x) { return x.id !== id; });
    if (rest.length !== list.length) write(rest);
  }
  // Classes still in progress. `resume_<id>` stays the only truth for the
  // position; from 90 % on the class is listened, there is nothing to resume.
  function list() {
    return read().map(function (e) {
      return Object.assign({}, e, { url: path(e.url), pos: getResumePosition(e.id) });
    }).filter(function (e) {
      if (!e.pos) return false;
      return e.dur > 0 ? e.pos / e.dur < 0.9 : !window.TTPListened.has(e.id);
    }).sort(function (a, b) { return (b.t || 0) - (a.t || 0); });
  }
  return { note: note, drop: drop, list: list, path: path, MAX: MAX };
})();

// ─── Autoplay next class ─────────────────────────────────────────────────────
// SINGLE implementation for every page: remember which list button started the
// sound; when that sound ends, click the next visible button of the same list,
// so the page's own handler loads it and marks it exactly like a user tap.
// Nothing to wire per page. A new kind of play button only needs a line in
// FAMILIES. No list (restored bar, main player of an episode page) = no chain.
window.TTPAutoplayNext = (function () {
  // One family = one list. `attrs` identify a class inside it (two buttons with
  // the same key, e.g. the home hero, are the same class).
  var FAMILIES = [
    { sel: '.play-btn', attrs: ['data-ep-id', 'data-audio', 'data-url', 'data-gidx'] },
    { sel: '.wk-play', attrs: ['data-i'] },
    { sel: '[data-play], .recent-card[data-idx]', attrs: ['data-play', 'data-idx'] },
    { sel: '[data-splay]', attrs: ['data-splay'] },
    { sel: '.recent-card[data-fidx]', attrs: ['data-fidx'] }
  ];
  var pending = null;   // button just clicked, waiting for its sound to start
  var chain = null;     // { fam, key, audio, src } of the sound started from a list

  function keyOf(fam, el) {
    for (var i = 0; i < fam.attrs.length; i++) {
      var v = el.getAttribute(fam.attrs[i]);
      if (v !== null) return v;
    }
    return null;
  }

  // Filtered out (duration, course language, closed panel). A class merely
  // folded behind "show more" (.ep-extra) still belongs to the list.
  function isHidden(el) {
    for (var n = el; n && n !== document.body; n = n.parentElement) {
      if (n.hidden || n.classList.contains('ttp-heard-hidden')) return true;
      if (!n.classList.contains('ep-extra') && getComputedStyle(n).display === 'none') return true;
    }
    return false;
  }

  function nextButton(fam, key) {
    var seen = {}, passed = false;
    var els = document.querySelectorAll(fam.sel);
    for (var i = 0; i < els.length; i++) {
      var k = keyOf(fam, els[i]);
      if (k === null || seen[k]) continue;
      seen[k] = true;
      if (k === key) passed = true;
      else if (passed && !isHidden(els[i])) return els[i];
    }
    // `null` = end of the rendered list, `false` = the list itself is gone.
    return passed ? null : false;
  }

  function playNext(from) {
    var btn = nextButton(from.fam, from.key);
    if (btn === null) {
      var more = document.querySelector('.load-more-btn');   // paginated list
      if (more) { more.click(); btn = nextButton(from.fam, from.key); }
    }
    if (!btn) return;
    var folded = btn.closest('.ep-extra');
    if (folded && getComputedStyle(folded).display === 'none') {
      var list = folded.parentElement;
      var unfold = list && list.parentElement && list.parentElement.querySelector('.show-more-btn');
      if (unfold) unfold.click();
    }
    // A browser may refuse play() in a background tab: the page or bar then
    // simply stays paused. Only 'ended' chains, so this can never loop.
    btn.click();
  }

  // Capture phase: runs before the page's own click handler.
  document.addEventListener('click', function (e) {
    var t = e.target;
    if (!t || !t.closest || t.closest('a')) return;
    for (var i = 0; i < FAMILIES.length; i++) {
      var el = t.closest(FAMILIES[i].sel);
      if (el) {
        var key = keyOf(FAMILIES[i], el);
        if (key !== null) pending = { fam: FAMILIES[i], key: key, at: Date.now() };
        return;
      }
    }
  }, true);

  // Media events do not bubble, but the capture phase sees every <audio>.
  document.addEventListener('play', function (e) {
    if (!pending || Date.now() - pending.at > 2000) return;
    var a = e.target;
    chain = { fam: pending.fam, key: pending.key, audio: a, src: a.currentSrc || a.src };
    pending = null;
  }, true);

  document.addEventListener('ended', function (e) {
    var a = e.target, c = chain;
    if (!c || c.audio !== a || c.src !== (a.currentSrc || a.src)) return;
    if (window.TTPPrefs.autoplayNext() !== 'on') return;
    // After every 'ended' listener: they clear the button state, the resume
    // position and send GA4 for the class that just finished.
    setTimeout(function () { if (chain === c && a.ended) playNext(c); }, 0);
  }, true);

  return { playNext: playNext };
})();

// ─── Listened classes ("✓ Écouté", "Reste à écouter") ────────────────────────
// SINGLE implementation for every page. A class counts as listened at 90 % or
// when it ends. `ttp_listened` = { key: timestamp }; one class is written under
// every key a list may know it by: video id, audio file (`a:`), episode page
// (`u:`). Rows are found in the DOM, so pages have nothing to wire.
// The filter uses its own class (not `hidden`), so it combines with the duration
// and course-language filters, and TTPAutoplayNext skips what it hides.
window.TTPListened = (function () {
  var KEY = 'ttp_listened', FILTER_KEY = 'ttp_filter_unheard', DONE = 0.9;
  var ITEMS = 'article.episode, li.episode, li.episode-item, li.ep-card, li.ep-item, ' +
    '.recent-card, .carousel-card:not(.is-channel), .dl-row, .fav-card, .ep-hero, a.search-result';
  var TITLES = '.ep-title, .episode-title, .recent-card-title, .carousel-card-title, ' +
    '.dl-row-title, .fav-card-title, .search-result-title, h1';
  var timer = null;

  function read() {
    try {
      var v = JSON.parse(localStorage.getItem(KEY) || '{}');
      return (v && typeof v === 'object') ? v : {};
    } catch (_) { return {}; }
  }
  function write(map) { try { localStorage.setItem(KEY, JSON.stringify(map)); } catch (_) {} }
  function isDone(map, keys) { return keys.some(function (k) { return map.hasOwnProperty(k); }); }
  function isId(k) { return k.indexOf('a:') !== 0 && k.indexOf('u:') !== 0; }
  function add(list, k) { if (k && list.indexOf(k) === -1) list.push(k); }

  function safeDecode(s) { try { return decodeURIComponent(s); } catch (_) { return s; } }

  function audioKeys(src) {
    var keys = [];
    if (!src) return keys;
    var u;
    try { u = new URL(src, location.href); } catch (_) { return keys; }
    if (u.protocol === 'data:' || u.protocol === 'blob:') return keys;
    var name = safeDecode(u.pathname.split('/').pop() || '');
    if (!name) return keys;
    keys.push('a:' + name);
    // Pipeline audio files are "<video id>_<title>.mp3".
    var m = /^([A-Za-z0-9_-]{11})_/.exec(name);
    if (m) keys.push(m[1]);
    return keys;
  }

  function pageKey(href) {
    try {
      var m = /([^\/]+\/[^\/]+-\d{4}-\d{2}-\d{2}\.html)$/.exec(safeDecode(new URL(href, location.href).pathname));
      return m ? 'u:' + m[1] : null;
    } catch (_) { return null; }
  }

  function itemKeys(el) {
    if (el._ttpKeys && el._ttpKeys.length) return el._ttpKeys;
    var keys = [];
    var nodes = [el].concat(Array.prototype.slice.call(
      el.querySelectorAll('[data-ep-id], [data-fav-ep], [data-ep], [data-audio], [data-url], a[href]')));
    nodes.forEach(function (n) {
      ['data-ep-id', 'data-fav-ep', 'data-ep'].forEach(function (a) { add(keys, n.getAttribute(a)); });
      ['data-audio', 'data-url'].forEach(function (a) {
        audioKeys(n.getAttribute(a)).forEach(function (k) { add(keys, k); });
      });
      if (n.tagName === 'A') add(keys, pageKey(n.getAttribute('href')));
    });
    el._ttpKeys = keys;
    return keys;
  }

  function keysForAudio(audio) {
    var src = audio.currentSrc || audio.src || '';
    var keys = audioKeys(src);
    add(keys, audio.getAttribute('data-ep-id'));
    var bar = window.TTPPlayer;
    if (bar && bar.audio() === audio) {
      var m = bar.meta() || {};
      // A bar restored on a legacy page may still describe another class.
      var same = true;
      try { same = !m.src || new URL(m.src, location.href).href === new URL(src, location.href).href; } catch (_) {}
      if (same && m.id && m.id !== m.src) add(keys, m.id);
    }
    if (audio.id === 'ep-audio') add(keys, pageKey(location.href));
    // Aliases carried by the rows of this page (episode page link, ids).
    Array.prototype.forEach.call(document.querySelectorAll(ITEMS), function (el) {
      var k = itemKeys(el);
      if (k.some(function (x) { return keys.indexOf(x) !== -1; })) k.forEach(function (x) { add(keys, x); });
    });
    return keys;
  }

  function mark(keys) {
    if (!keys.length) return;
    var map = read(), now = Date.now();
    keys.forEach(function (k) { if (!map[k]) map[k] = now; });
    write(map);
    keys.filter(isId).forEach(function (k) { try { localStorage.removeItem('resume_' + k); } catch (_) {} });
    refresh();
  }

  function unmark(keys) {
    var map = read(), stamps = {};
    keys.forEach(function (k) { if (map[k]) stamps[map[k]] = true; });
    Object.keys(map).forEach(function (k) {
      if (stamps[map[k]]) {
        delete map[k];
        if (isId(k)) { try { localStorage.removeItem('resume_' + k); } catch (_) {} }
      }
    });
    write(map);
    refresh();
  }

  function filterOn() {
    try { return localStorage.getItem(FILTER_KEY) === '1'; } catch (_) { return false; }
  }
  function setFilter(on) {
    try { localStorage.setItem(FILTER_KEY, on ? '1' : '0'); } catch (_) {}
    refresh();
  }

  function injectCSS() {
    if (document.getElementById('ttp-heard-css')) return;
    var s = document.createElement('style');
    s.id = 'ttp-heard-css';
    s.textContent =
      '.ttp-heard-hidden{display:none!important}' +
      '.ttp-heard{display:flex;align-items:center;gap:8px;margin:3px 0}' +
      '.ttp-heard-badge{display:inline-block;font-size:.68rem;font-weight:700;line-height:1.5;padding:1px 8px;' +
        'border-radius:10px;border:1px solid currentColor;color:#2e8b57;cursor:pointer;white-space:nowrap}' +
      '.ttp-heard-badge.is-progress{color:var(--color-accent, #e87722);cursor:default}' +
      '.ttp-heard-bar{flex:1;max-width:90px;height:3px;border-radius:2px;overflow:hidden;background:var(--color-border, #ddd)}' +
      '.ttp-heard-bar i{display:block;height:100%;background:var(--color-accent, #e87722)}' +
      '.ttp-unheard-row{display:flex;margin:0 0 12px}' +
      '.ttp-unheard-btn{font-family:inherit;font-size:.76rem;font-weight:600;padding:5px 13px;border-radius:20px;cursor:pointer;' +
        'border:1px solid var(--color-border, #ddd);background:var(--color-surface, #fff);color:var(--color-text-subtle, #666)}' +
      '.ttp-unheard-btn[aria-pressed=true]{background:#2e8b57;border-color:#2e8b57;color:#fff}';
    document.head.appendChild(s);
  }

  function state(el, map) {
    var keys = itemKeys(el);
    if (isDone(map, keys)) return { name: 'done' };
    var pos = 0;
    keys.filter(isId).forEach(function (k) { pos = pos || getResumePosition(k); });
    if (!pos) return { name: '' };
    var holder = el.closest('[data-ep-dur], [data-dur]');
    var dur = holder ? parseInt(holder.getAttribute('data-ep-dur') || holder.getAttribute('data-dur'), 10) : 0;
    return { name: 'progress', pct: dur > 0 ? Math.min(100, Math.round(pos / dur * 100)) : 0 };
  }

  function badge(st) {
    var box = document.createElement('div');
    box.className = 'ttp-heard';
    var b = document.createElement('span');
    b.className = 'ttp-heard-badge';
    if (st.name === 'done') {
      var hint = _t3('Marquer comme non écouté', 'Mark as not listened', 'סמן כלא נשמע');
      b.textContent = _t3('✓ Écouté', '✓ Listened', '✓ נשמע');
      b.setAttribute('role', 'button');
      b.setAttribute('tabindex', '0');
      b.title = hint;
      b.setAttribute('aria-label', b.textContent + ' — ' + hint);
    } else {
      b.classList.add('is-progress');
      b.textContent = _t3('En cours', 'In progress', 'בהאזנה');
    }
    box.appendChild(b);
    if (st.pct) {
      var bar = document.createElement('span');
      bar.className = 'ttp-heard-bar';
      var fill = document.createElement('i');
      fill.style.width = st.pct + '%';
      bar.appendChild(fill);
      box.appendChild(bar);
    }
    return box;
  }

  function filterButton() {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'ttp-unheard-btn';
    b.addEventListener('click', function () { setFilter(!filterOn()); });
    return b;
  }

  function paintFilter(items, hidden) {
    // Third-party sites embed embed.html: badges only, no filter there.
    if (/\/embed(\.html)?$/.test(location.pathname)) return;
    var hosts = document.querySelectorAll('.dur-filter, #dur-filter-row');
    var own = document.querySelector('.ttp-unheard-row');
    if (hosts.length) {
      if (own) own.remove();
      Array.prototype.forEach.call(hosts, function (h) {
        if (!h.querySelector('.ttp-unheard-btn')) h.appendChild(filterButton());
      });
    } else if (!own) {
      var first = Array.prototype.filter.call(items, function (el) {
        return !el.matches('.ep-hero, a.search-result') && !el.closest('#player');
      })[0];
      if (first) {
        own = document.createElement('div');
        own.className = 'ttp-unheard-row';
        own.appendChild(filterButton());
        var list = first.parentElement;
        list.parentElement.insertBefore(own, list);
      }
    }
    var on = filterOn();
    var label = _t3('Reste à écouter', 'Not listened yet', 'טרם נשמע');
    if (on && hidden) label += ' · ' + hidden + ' ' + _t3('masqué(s)', 'hidden', 'מוסתרים');
    Array.prototype.forEach.call(document.querySelectorAll('.ttp-unheard-btn'), function (b) {
      if (b.textContent !== label) b.textContent = label;
      if (b.getAttribute('aria-pressed') !== String(on)) b.setAttribute('aria-pressed', String(on));
    });
  }

  function refresh() {
    if (!document.body) return;
    injectCSS();
    var map = read(), on = filterOn(), hidden = 0;
    var items = document.querySelectorAll(ITEMS);
    Array.prototype.forEach.call(items, function (el) {
      var st = state(el, map);
      var sig = st.name + ':' + (st.pct || 0);
      var old = el.querySelector('.ttp-heard');
      if (el._ttpSig !== sig || (!!st.name) !== !!old) {
        if (old) old.remove();
        el._ttpSig = sig;
        if (st.name) {
          var title = el.querySelector(TITLES);
          if (title) title.insertAdjacentElement('afterend', badge(st));
          else el.appendChild(badge(st));
        }
      }
      // Never the row being played, nor an explicit search result or the page's own class.
      var hide = on && st.name === 'done' && !el.matches('.ep-hero, a.search-result') &&
        !el.querySelector('.play-btn.playing');
      el.classList.toggle('ttp-heard-hidden', hide);
      if (hide) hidden++;
    });
    paintFilter(items, hidden);
  }

  function schedule() {
    if (timer) return;
    timer = setTimeout(function () { timer = null; refresh(); }, 120);
  }

  function track(e) {
    var a = e.target;
    if (!a || a.tagName !== 'AUDIO') return;
    var src = a.currentSrc || a.src || '';
    var ratio = (isFinite(a.duration) && a.duration > 0) ? a.currentTime / a.duration : 0;
    if (e.type === 'ended' || ratio >= DONE) {
      if (a._ttpMarked !== src) { a._ttpMarked = src; mark(keysForAudio(a)); }
      return;
    }
    // Pages that drive the bar's <audio> themselves save no position: keep one.
    if (e.type === 'timeupdate' && a.currentTime > 5) {
      var meta = window.TTPPlayer && window.TTPPlayer.meta();
      if (a.id === 'player-audio' && !(meta && meta.id)) {
        var id = audioKeys(src).filter(isId)[0];
        if (id) { try { localStorage.setItem('resume_' + id, Math.floor(a.currentTime)); } catch (_) {} }
      }
    }
  }
  // Media events do not bubble, but the capture phase sees every <audio>.
  document.addEventListener('timeupdate', track, true);
  document.addEventListener('ended', track, true);
  ['play', 'pause', 'ended'].forEach(function (ev) { document.addEventListener(ev, schedule, true); });

  // Window capture: a tap on the badge must not also play or open the card.
  function onBadge(e) {
    if (e.type === 'keydown' && e.key !== 'Enter' && e.key !== ' ') return;
    var b = e.target && e.target.closest && e.target.closest('.ttp-heard-badge');
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    var item = b.closest(ITEMS);
    if (!item || b.classList.contains('is-progress')) return;
    if (window.confirm(_t3('Marquer ce cours comme non écouté ?', 'Mark this class as not listened?',
                           'לסמן את השיעור כלא נשמע?'))) unmark(itemKeys(item));
  }
  window.addEventListener('click', onBadge, true);
  window.addEventListener('keydown', onBadge, true);

  function start() {
    refresh();
    new MutationObserver(function (muts) {
      var relevant = muts.some(function (m) {
        return !(m.target.closest && m.target.closest('#player'));
      });
      if (relevant) schedule();
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
  window.addEventListener('storage', schedule);
  window.addEventListener('pageshow', schedule);

  return {
    refresh: refresh, filterOn: filterOn, setFilter: setFilter, mark: mark, unmark: unmark,
    has: function (id) { return !!id && read().hasOwnProperty(id); },
    idForAudio: function (src) { return audioKeys(src).filter(isId)[0] || ''; },
    keysForAudio: keysForAudio
  };
})();

(function initTTPPlayer() {
  var run = function () { try { window.TTPPlayer.ensure(); } catch (_) {} };
  // Wait for the full document, never just for <body>: several pages load
  // utils.js ABOVE their own legacy `<div id="player">`, and building the bar
  // mid-parse would miss it and leave the page with two bars.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
})();
