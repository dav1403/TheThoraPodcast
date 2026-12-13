/*
 * « Proposer une chaîne » — formulaire de demande d'intégration d'une chaîne.
 *
 * Usage : poser <section id="channel-request"></section> là où le formulaire doit
 * apparaître (fin de page, avant le footer) et charger ce script avec `defer`.
 * Autonome : ses textes (fr/en/he, langue lue dans localStorage 'lang', la page se
 * recharge quand on la change), ses styles (variables CSS du thème clair/sombre).
 *
 * Les envois vont à la Web App Apps Script « TTP — Demandes de chaînes »
 * (apps-script/demandes-chaines/), qui écrit dans un Google Sheet et prévient David
 * par mail. Le jeton ci-dessous est PUBLIC par construction (site statique) : il
 * écarte seulement les robots génériques. Le filtre anti-spam est le champ piège
 * `website`, invisible pour un humain.
 *
 * Ouverture directe : un lien vers #proposer-une-chaine fait défiler jusqu'au bloc
 * (utilisé par l'app mobile et le menu).
 */
(function () {
  'use strict';
  var ENDPOINT = 'https://script.google.com/macros/s/AKfycbxhIyLRIgCK77lSktNomb0dB3SOVDM4IyPYrx9ztb8AB5gVc0ie4fcuBv0nzQxm22lafQ/exec';
  var TOKEN = 'OwFSMbPolZQXFNhmbBXsWHcz';

  var T = {
    fr: {
      title: 'Proposer une chaîne',
      intro: 'Vous connaissez un rav dont les cours devraient être ici ? Envoyez-nous sa chaîne YouTube : nous l\'examinons et revenons vers vous.',
      rav_name: 'Nom du rav', youtube_url: 'Lien de la chaîne YouTube', other_url: 'Autre lien (site, podcast…)',
      langue: 'Langue des cours', relation: 'Vous êtes', accord_rav: 'Le rav est-il d\'accord ?',
      contact_name: 'Votre nom', contact_email: 'Votre e-mail', message: 'Message (facultatif)',
      opt_fr: 'Français', opt_he: 'Hébreu', opt_en: 'Anglais', opt_other: 'Autre',
      rel_rav: 'Le rav lui-même', rel_team: 'Son entourage / son équipe', rel_listener: 'Un auditeur',
      acc_yes: 'Oui', acc_no: 'Pas encore', acc_unknown: 'Je ne sais pas',
      choose: '— Choisir —', optional: 'facultatif',
      submit: 'Envoyer la proposition', sending: 'Envoi…',
      ok: 'Merci ! Votre proposition est bien reçue. Nous vous répondrons par e-mail.',
      err_channel: 'Indiquez au moins le nom du rav ou un lien.',
      err_email: 'Indiquez une adresse e-mail valide pour que nous puissions vous répondre.',
      err_send: 'L\'envoi a échoué. Réessayez, ou écrivez-nous à thetorahpodcast@gmail.com.'
    },
    en: {
      title: 'Suggest a channel',
      intro: 'Know a rabbi whose classes belong here? Send us their YouTube channel: we will review it and get back to you.',
      rav_name: 'Rabbi\'s name', youtube_url: 'YouTube channel link', other_url: 'Other link (website, podcast…)',
      langue: 'Language of the classes', relation: 'You are', accord_rav: 'Does the rabbi agree?',
      contact_name: 'Your name', contact_email: 'Your email', message: 'Message (optional)',
      opt_fr: 'French', opt_he: 'Hebrew', opt_en: 'English', opt_other: 'Other',
      rel_rav: 'The rabbi himself', rel_team: 'His team / relatives', rel_listener: 'A listener',
      acc_yes: 'Yes', acc_no: 'Not yet', acc_unknown: 'I don\'t know',
      choose: '— Choose —', optional: 'optional',
      submit: 'Send suggestion', sending: 'Sending…',
      ok: 'Thank you! Your suggestion has been received. We will reply by email.',
      err_channel: 'Please give at least the rabbi\'s name or a link.',
      err_email: 'Please enter a valid email so we can reply.',
      err_send: 'Sending failed. Please try again, or write to thetorahpodcast@gmail.com.'
    },
    he: {
      title: 'הציעו ערוץ',
      intro: 'מכירים רב שהשיעורים שלו צריכים להיות כאן? שלחו לנו את ערוץ היוטיוב שלו: נבדוק ונחזור אליכם.',
      rav_name: 'שם הרב', youtube_url: 'קישור לערוץ היוטיוב', other_url: 'קישור אחר (אתר, פודקאסט…)',
      langue: 'שפת השיעורים', relation: 'אתם', accord_rav: 'האם הרב מסכים?',
      contact_name: 'השם שלכם', contact_email: 'האימייל שלכם', message: 'הודעה (לא חובה)',
      opt_fr: 'צרפתית', opt_he: 'עברית', opt_en: 'אנגלית', opt_other: 'אחר',
      rel_rav: 'הרב עצמו', rel_team: 'הצוות / המקורבים שלו', rel_listener: 'מאזין',
      acc_yes: 'כן', acc_no: 'עדיין לא', acc_unknown: 'לא יודע',
      choose: '— בחרו —', optional: 'לא חובה',
      submit: 'שליחת ההצעה', sending: 'שולח…',
      ok: 'תודה! ההצעה התקבלה. נחזור אליכם במייל.',
      err_channel: 'נא לציין לפחות את שם הרב או קישור.',
      err_email: 'נא להזין כתובת אימייל תקינה כדי שנוכל לחזור אליכם.',
      err_send: 'השליחה נכשלה. נסו שוב, או כתבו ל-thetorahpodcast@gmail.com.'
    }
  };

  var CSS = [
    '.cr-box{position:relative;max-width:860px;margin:40px auto 0;padding:0 16px;scroll-margin-top:80px}',
    '.cr-card{background:var(--color-surface,#fff);border:1px solid var(--color-border,#ddd);border-radius:14px;padding:22px 20px}',
    '.cr-card h2{margin:0 0 6px;font-size:1.25rem;color:var(--color-heading,var(--color-text,#222))}',
    '.cr-intro{margin:0 0 16px;color:var(--color-text-tertiary,#555);font-size:.92rem;line-height:1.5}',
    '.cr-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px 14px}',
    '.cr-full{grid-column:1/-1}',
    '.cr-field label{display:block;font-size:.8rem;font-weight:600;margin-bottom:4px;color:var(--color-text-secondary,#333)}',
    '.cr-field label small{font-weight:400;color:var(--color-text-subtle,#888)}',
    '.cr-field input,.cr-field select,.cr-field textarea{width:100%;box-sizing:border-box;padding:10px 12px;min-height:44px;border:1px solid var(--color-border,#ddd);border-radius:10px;background:var(--color-bg,#f5f5f0);color:var(--color-text,#222);font:inherit;font-size:.95rem}',
    '.cr-field textarea{min-height:80px;resize:vertical}',
    '.cr-field input:focus,.cr-field select:focus,.cr-field textarea:focus{outline:2px solid var(--color-accent,#e87722);outline-offset:1px}',
    // Masqué sans décalage : un left:-9999px élargit la page de 10 000 px en hébreu (RTL).
    '.cr-hp{position:absolute!important;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}',
    '.cr-actions{margin-top:16px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}',
    '.cr-submit{background:var(--color-accent,#e87722);color:var(--color-on-accent,#fff);border:0;border-radius:10px;padding:12px 20px;min-height:44px;font:inherit;font-weight:600;cursor:pointer}',
    '.cr-submit[disabled]{opacity:.6;cursor:default}',
    '.cr-msg{font-size:.9rem;margin:0}',
    '.cr-msg.cr-err{color:#c0392b}',
    '[data-theme="dark"] .cr-msg.cr-err{color:#ff8a7a}',
    '.cr-done{font-size:1rem;line-height:1.5;color:var(--color-text,#222);margin:0}',
    '@media (max-width:600px){.cr-grid{grid-template-columns:1fr}.cr-spacer{display:none}}'
  ].join('');

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function render(mount) {
    var lang = 'fr';
    try { lang = localStorage.getItem('lang') || 'fr'; } catch (e) {}
    var t = T[lang] || T.fr;

    var style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);

    function input(name, type, full, opt) {
      return '<div class="cr-field' + (full ? ' cr-full' : '') + '"><label for="cr-' + name + '">' + esc(t[name]) +
        (opt ? ' <small>(' + esc(t.optional) + ')</small>' : '') + '</label>' +
        '<input id="cr-' + name + '" name="' + name + '" type="' + type + '" maxlength="500"' +
        (type === 'url' ? ' inputmode="url" dir="ltr" placeholder="https://"' : '') +
        (type === 'email' ? ' autocomplete="email" dir="ltr" required' : '') + '></div>';
    }
    function select(name, opts) {
      return '<div class="cr-field"><label for="cr-' + name + '">' + esc(t[name]) + '</label>' +
        '<select id="cr-' + name + '" name="' + name + '"><option value="">' + esc(t.choose) + '</option>' +
        opts.map(function (o) { return '<option value="' + o[0] + '">' + esc(t[o[1]]) + '</option>'; }).join('') +
        '</select></div>';
    }

    mount.id = 'proposer-une-chaine';
    mount.className = 'cr-box';
    mount.innerHTML =
      '<div class="cr-card"><h2>' + esc(t.title) + '</h2><p class="cr-intro">' + esc(t.intro) + '</p>' +
      '<form novalidate><div class="cr-grid">' +
      input('rav_name', 'text', false) + input('youtube_url', 'url', false) +
      input('other_url', 'url', true, true) +
      select('langue', [['fr', 'opt_fr'], ['he', 'opt_he'], ['en', 'opt_en'], ['other', 'opt_other']]) +
      select('relation', [['rav', 'rel_rav'], ['entourage', 'rel_team'], ['auditeur', 'rel_listener']]) +
      select('accord_rav', [['oui', 'acc_yes'], ['pas_encore', 'acc_no'], ['ne_sait_pas', 'acc_unknown']]) +
      '<div class="cr-spacer"></div>' +
      input('contact_name', 'text', false, true) + input('contact_email', 'email', false) +
      '<div class="cr-field cr-full"><label for="cr-message">' + esc(t.message) + '</label>' +
      '<textarea id="cr-message" name="message" maxlength="2000"></textarea></div>' +
      '<div class="cr-hp" aria-hidden="true"><label>Website<input name="website" tabindex="-1" autocomplete="off"></label></div>' +
      '</div><div class="cr-actions"><button type="submit" class="cr-submit">' + esc(t.submit) + '</button>' +
      '<p class="cr-msg" role="status" aria-live="polite"></p></div></form></div>';

    var form = mount.querySelector('form');
    var msg = mount.querySelector('.cr-msg');
    var btn = mount.querySelector('.cr-submit');

    function fail(text) { msg.className = 'cr-msg cr-err'; msg.textContent = text; }

    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var data = {};
      Array.prototype.forEach.call(form.elements, function (el) {
        if (el.name) data[el.name] = (el.value || '').trim();
      });
      if (!data.rav_name && !data.youtube_url && !data.other_url) return fail(t.err_channel);
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(data.contact_email)) return fail(t.err_email);

      data.token = TOKEN;
      data.source = /[?&]src=app\b/.test(location.search) ? 'app' : 'site';
      data.ui_lang = lang;
      data.page = location.pathname;

      btn.disabled = true; btn.textContent = t.sending; msg.textContent = ''; msg.className = 'cr-msg';
      // text/plain : requête « simple », pas de pré-vol CORS (Apps Script n'y répond pas).
      fetch(ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'text/plain;charset=utf-8' }, body: JSON.stringify(data) })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (!res || !res.ok) throw new Error(res && res.error || 'unknown');
          mount.querySelector('.cr-card').innerHTML = '<h2>' + esc(t.title) + '</h2><p class="cr-done">' + esc(t.ok) + '</p>';
          if (typeof gtag === 'function') { try { gtag('event', 'channel_request', { source: data.source }); } catch (e) {} }
        })
        .catch(function () {
          btn.disabled = false; btn.textContent = t.submit; fail(t.err_send);
        });
    });

    if (location.hash === '#proposer-une-chaine') {
      setTimeout(function () { mount.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 300);
    }
  }

  function init() {
    var mount = document.getElementById('channel-request');
    if (mount) render(mount);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
