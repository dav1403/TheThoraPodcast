/**
 * TTP — Demandes d'intégration de chaîne (formulaire du site / de l'app).
 *
 * Copie adaptée de la brique layOS B6 `webhookFormToSheet.gs`
 * (C:\Users\David\AI\layOS\bricks\webhookFormToSheet.gs). Écarts assumés :
 *  - FORM_TOKEN est une CONSTANTE publique : le formulaire vit sur un site statique,
 *    le jeton y est forcément visible. Il ne sert qu'à écarter les robots génériques
 *    qui postent sur n'importe quelle URL /exec ; le vrai filtre anti-spam est le
 *    champ piège `website` + les limites de taille.
 *  - Le Sheet est le conteneur du script (pas de Script Property SHEET_ID à poser).
 *  - Champs fixes (FIELDS) et validation minimale côté serveur.
 *
 * Projet : https://script.google.com/home/projects/14XEyc1FsCSvkiVoV-1jCPTdMGUXt9_QdQIyukbc6idNLUFqIKxdSODiY/edit?authuser=davidlayani1@gmail.com
 * Sheet  : https://docs.google.com/spreadsheets/d/10tgNpBhfFzLc2rM63_lSm2WvdawurFyr1J3HjYoTiB8/edit?authuser=davidlayani1@gmail.com
 */

var FORM_TOKEN = 'OwFSMbPolZQXFNhmbBXsWHcz';
var SHEET_ID = '10tgNpBhfFzLc2rM63_lSm2WvdawurFyr1J3HjYoTiB8';
var TAB = 'Demandes';
var PING_TO = 'davidlayani1@gmail.com';
var MAX_LEN = 2000;

// Ordre des colonnes (après l'horodatage). Ne pas réordonner : le Sheet en dépend.
var FIELDS = [
  'rav_name', 'youtube_url', 'other_url', 'langue', 'relation', 'accord_rav',
  'contact_name', 'contact_email', 'message', 'source', 'ui_lang', 'page'
];
var HEADERS = ['Reçu le'].concat(FIELDS).concat(['Statut']);

function doPost(e) {
  try {
    var body = parseBody_(e);
    if (body.token !== FORM_TOKEN) return json_({ ok: false, error: 'unauthorized' });

    // Champ piège : un humain ne le voit pas, un robot le remplit. On répond « ok »
    // pour ne pas lui apprendre qu'il a été repéré, mais on n'écrit rien.
    if (body.website) return json_({ ok: true });

    var p = {};
    FIELDS.forEach(function (f) {
      var v = body[f];
      p[f] = (v === undefined || v === null) ? '' : String(v).slice(0, MAX_LEN).trim();
    });
    if (!p.rav_name && !p.youtube_url && !p.other_url) {
      return json_({ ok: false, error: 'missing_channel' });
    }
    if (p.contact_email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(p.contact_email)) {
      return json_({ ok: false, error: 'bad_email' });
    }

    var sheet = sheet_();
    var row = [new Date()].concat(FIELDS.map(function (f) { return neutralize_(p[f]); }));
    row.push('À examiner');
    sheet.appendRow(row);

    ping_(p);
    return json_({ ok: true });
  } catch (err) {
    try { Logger.log('doPost failed: ' + err + '\n' + (err && err.stack)); } catch (ignore) {}
    alert_(err);
    return json_({ ok: false, error: 'server_error' });
  }
}

/** Réponse simple à un GET (sonde de santé, ouverture de l'URL dans un navigateur). */
function doGet() {
  return json_({ ok: true, service: 'ttp-demandes-chaines' });
}

/**
 * À exécuter UNE fois dans l'éditeur par le propriétaire : accorde les autorisations
 * (Sheets + envoi de mail) et pose la ligne d'en-tête. Sans ça, la Web App échoue.
 */
function autoriser() {
  sheet_();
  Logger.log('OK — autorisations accordées, onglet « ' + TAB + ' » prêt. Quota mail restant : ' +
             MailApp.getRemainingDailyQuota());
}

function sheet_() {
  var ss = SpreadsheetApp.openById(SHEET_ID);
  var sh = ss.getSheetByName(TAB);
  if (!sh) {
    sh = ss.getSheets()[0];
    sh.setName(TAB);
  }
  if (sh.getLastRow() === 0) {
    sh.appendRow(HEADERS);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, HEADERS.length).setFontWeight('bold');
  }
  return sh;
}

/** Empêche l'interprétation d'une saisie comme formule (=, +, -, @). */
function neutralize_(v) {
  return /^[=+\-@]/.test(v) ? "'" + v : v;
}

function parseBody_(e) {
  if (!e || !e.postData || !e.postData.contents) return {};
  try {
    var o = JSON.parse(e.postData.contents);
    return (o && typeof o === 'object') ? o : {};
  } catch (err) {
    return {};
  }
}

function ping_(p) {
  try {
    var lines = FIELDS.map(function (f) { return f + ' : ' + (p[f] || '—'); });
    MailApp.sendEmail(
      PING_TO,
      '[TTP] Demande de chaîne : ' + (p.rav_name || p.youtube_url || p.other_url),
      'Nouvelle demande d\'intégration reçue depuis ' + (p.source || 'le site') + '.\n\n' +
      lines.join('\n') +
      '\n\nSuivi : https://docs.google.com/spreadsheets/d/' + SHEET_ID + '/edit?authuser=davidlayani1@gmail.com\n' +
      'Ajouter la chaîne : https://github.com/dav1403/TheThoraPodcast/actions/workflows/add_channel.yml\n'
    );
    Logger.log('Quota mail restant : ' + MailApp.getRemainingDailyQuota());
  } catch (mailErr) {
    try { Logger.log('ping_ failed: ' + mailErr); } catch (ignore) {}
  }
}

function alert_(err) {
  try {
    MailApp.sendEmail(PING_TO, '[ECHEC] TTP — formulaire Demandes de chaînes',
      'doPost a échoué : ' + err + '\n\n' + (err && err.stack) +
      '\n\nProjet : https://script.google.com/home/projects/14XEyc1FsCSvkiVoV-1jCPTdMGUXt9_QdQIyukbc6idNLUFqIKxdSODiY/edit?authuser=davidlayani1@gmail.com');
  } catch (ignore) {}
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o))
    .setMimeType(ContentService.MimeType.JSON);
}
