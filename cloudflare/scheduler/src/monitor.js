/**
 * TTP monitoring — pure rules (no I/O, no clock, no notification).
 *
 * evaluate() takes what is observable from outside GitHub Actions (the runs of
 * the pipeline, the site deployments, the health record written by
 * scripts/pipeline_health.py) plus its own previous state, and returns the
 * incidents to open, escalate, remind or close.
 *
 * Levels: 1 technical incident (nothing gets published), 2 divergence (a course
 * is at the source and not on TTP), 3 degradation (it works, but worse).
 *
 * Rules against false alerts:
 *  - a rav who publishes nothing never raises anything: level 2 needs a course
 *    seen at the source, importable, and missing here;
 *  - an incident is notified once, after `confirm` consecutive observations;
 *  - what could not be observed neither opens nor closes an incident;
 *  - while the pipeline is stopped its consequences are not notified;
 *  - more than `groupAbove` channels in trouble = one grouped incident.
 *
 * Titles and actions are in French: they are what the owner reads.
 */

const H = 3600e3;

export const DEFAULTS = {
  // Replayed on 90 real days (29/09-27/12/2026, 5-6 runs a day obtained out of
  // 48): 6 h = 86 alerts, 56 of them over within 2 h; 12 h = 8 alerts. To be
  // lowered to 4 with the external scheduler (NO_SUCCESS_HOURS): simulated at
  // 12 runs a day with 5 % failures, 3 h = 11 alerts a quarter, 4 h = 1.
  noSuccessH: 12,
  stuckH: 2.5,          // longest useful run is ~65 min; the state lease lasts 200 min
  failedRuns: 2,        // consecutive failed runs with nothing published
  deployLagH: 2,        // state published but site not redeployed
  courseLateH: 12,      // importable course missing on TTP
  sourceErrors: 3,      // consecutive runs that could not read a channel
  recordStaleH: 14,     // the gate lets at most ~6 h pass between two full runs
  freshTarget: 95, freshMinSample: 20,   // % of courses online within 3 h
  blindTicks: 3,
  groupAbove: 3,
  confirm: { 1: 2, 2: 2, 3: 4 },
  clear: 2,             // clean observations before "back to normal"
  escalateH: 48,        // an open level 2 becomes level 1
  remindH: 24,          // level 1 only
  historyMax: 100,
};

const t = (iso) => (iso ? Date.parse(iso) : NaN);
const hours = (ms) => Math.round((ms / H) * 10) / 10;
const max = (list) => list.reduce((a, b) => (b > a ? b : a), -Infinity);

export function summarizeRuns(runs) {
  const list = [...(runs || [])].sort((a, b) => t(b.created_at) - t(a.created_at));
  const active = list.filter((r) => r.status !== 'completed');
  const done = list.filter((r) => r.status === 'completed' && !['cancelled', 'skipped'].includes(r.conclusion));
  return { list, active, done };
}

/** Findings of one observation: [{key, family, level, title, cause, action, since}] + the families observed. */
export function check({ now, runs, deploys, health }, cfg = DEFAULTS) {
  const out = [];
  const seen = new Set();
  const add = (family, key, level, title, cause, action, since, quick = false) =>
    out.push({ family, key, level, title, cause, action, since: new Date(since).toISOString(), quick });

  let stopped = false;
  if (runs) {
    seen.add('runs');
    const { active, done } = summarizeRuns(runs);
    // A run that ends red because of one channel has published the others.
    const published = (r) => r.conclusion === 'success'
      || (health && health.run && health.run.published && String(health.run.id) === String(r.id));
    const lastOk = max(done.filter(published).map((r) => t(r.updated_at || r.created_at)));
    const oldest = t((runs[runs.length - 1] || {}).created_at);
    const ref = Number.isFinite(lastOk) ? lastOk : oldest;
    const failed = [];
    for (const r of done) { if (published(r)) break; failed.push(r); }
    const running = active.filter((r) => r.status === 'in_progress');
    const longest = running.map((r) => t(r.run_started_at || r.created_at)).sort()[0];

    if (Number.isFinite(ref) && now - ref > cfg.noSuccessH * H) {
      stopped = true;
      const [cause, action] = failed.length
        ? [`les ${failed.length} dernières exécutions ont échoué`, 'ouvrir le journal de la dernière exécution en échec']
        : longest ? [`une exécution tourne depuis ${hours(now - longest)} h`, 'l’annuler dans GitHub puis en relancer une']
        : active.length ? ['une exécution attend un robot GitHub', 'vérifier githubstatus.com, puis relancer']
        : ['GitHub n’a démarré aucune exécution', 'lancer « Update Podcast Feeds » à la main'];
      add('runs', 'pipeline:stopped', 1, `Aucune mise à jour réussie depuis ${hours(now - ref)} h`, cause, action, ref, true);
    } else if (failed.length >= cfg.failedRuns) {
      add('runs', 'pipeline:failing', 1, `${failed.length} exécutions en échec de suite`,
        'erreur commune à toute la chaîne de traitement', 'ouvrir le journal de la dernière exécution en échec',
        t(failed[failed.length - 1].created_at));
    }
    if (!stopped && longest && now - longest > cfg.stuckH * H) {
      add('runs', 'pipeline:stuck', 1, `Exécution bloquée depuis ${hours(now - longest)} h`,
        'téléchargement ou étape sans fin', 'l’annuler dans GitHub : la suivante reprend l’état publié', longest);
    }
  }

  if (health && !stopped) {
    seen.add('health');
    const last = health.last || {};
    const channels = Object.entries(health.channels || {});
    if (now - t(health.generated_at) > cfg.recordStaleH * H) {
      // Old facts prove nothing about the channels any more.
      seen.delete('health');
      seen.add('record');
      add('record', 'record:stale', 3, 'Relevé de santé périmé', 'l’étape « pipeline health » ne s’écrit plus',
        'lire cette étape dans la dernière exécution', t(health.generated_at));
    } else {
      seen.add('record');
      if (health.scope === 'general_incident') {
        const auth = health.run && health.run.auth_error;
        add('health', 'youtube:general', 1, 'Collecte YouTube impossible',
          auth ? 'YouTube refuse la connexion (cookies expirés)' : 'la moitié des chaînes au moins est illisible',
          auth ? 'renouveler les cookies YouTube' : 'vérifier le quota et l’état de YouTube', t(health.generated_at));
      } else {
        const bad = [];
        for (const [slug, c] of channels) {
          const lag = Math.max(0, ...(c.missing || []).filter((m) => m.status === 'ok')
            .map((m) => (m.age_h || 0) + (now - t(health.generated_at)) / H));
          if (lag > cfg.courseLateH) {
            const n = c.missing.filter((m) => m.status === 'ok').length;
            bad.push([slug, `${slug} : ${n} cours absent(s) de TTP depuis ${Math.round(lag)} h`,
              c.cause ? `téléchargement en échec (${c.cause})` : 'cours vu à la source, pas encore importé',
              'relancer un import ; si l’échec se répète, ouvrir le journal', now - lag * H]);
          } else if ((c.source_errors || 0) >= cfg.sourceErrors) {
            bad.push([slug, `${slug} : source illisible ${c.source_errors} fois de suite`,
              'chaîne renommée, supprimée ou flux en panne', 'ouvrir la chaîne et vérifier son adresse', t(c.status_since)]);
          } else if (c.status === 'channel_error') {
            bad.push([slug, `${slug} : erreur de traitement`, `erreur ${c.cause || 'inconnue'}`,
              'ouvrir le journal de l’exécution, les autres chaînes sont à jour', t(c.status_since)]);
          }
        }
        if (bad.length > cfg.groupAbove) {
          add('health', 'channels:many', 2, `${bad.length} chaînes en retard ou en erreur`,
            'cause probablement commune : ' + bad.slice(0, 5).map((b) => b[0]).join(', '),
            'traiter d’abord la cause commune (journal de la dernière exécution)', Math.min(...bad.map((b) => b[4])));
        } else {
          for (const [slug, title, cause, action, since] of bad) add('health', `channel:${slug}`, 2, title, cause, action, since);
        }
      }
      const f = health.freshness || {};
      if ((f.n || 0) >= cfg.freshMinSample && f.under_3h < cfg.freshTarget) {
        add('health', 'freshness:low', 3, `${f.under_3h} % des cours en ligne en moins de 3 h (objectif ${cfg.freshTarget} %)`,
          'trop peu d’exécutions réelles, ou exécutions trop longues', 'regarder le nombre d’exécutions par jour',
          t(health.generated_at));
      }
    }
    if (deploys && last.state_published) {
      seen.add('deploys');
      const lastDeploy = max(deploys.filter((d) => d.conclusion === 'success').map((d) => t(d.created_at)));
      const pub = t(last.state_published);
      if (lastDeploy < pub - 0.25 * H && now - pub > cfg.deployLagH * H) {
        add('deploys', 'site:not_deployed', 1, `Cours importés mais site non mis à jour depuis ${hours(now - pub)} h`,
          'le déploiement du site échoue ou ne démarre pas', 'relancer « Deploy site »', pub);
      }
    }
  }
  return { findings: out, seen, stopped };
}

export function emptyState() {
  return { version: 1, incidents: {}, history: [], blind: 0 };
}

/** One observation -> { state, notifications, findings }. Does not modify `state`. */
export function evaluate(input, previous, config = {}) {
  const cfg = { ...DEFAULTS, ...config };
  const { now } = input;
  const iso = new Date(now).toISOString();
  const state = JSON.parse(JSON.stringify(previous && previous.version === 1 ? previous : emptyState()));
  // An empty list, or one older than what was already seen, is a wrong answer of
  // GitHub, not an observation: it must neither alert nor reassure.
  const newest = max((input.runs || []).map((r) => t(r.created_at)));
  if (input.runs && (!Number.isFinite(newest) || newest < t(state.newest_run))) input = { ...input, runs: null };
  else if (input.runs) state.newest_run = new Date(newest).toISOString();
  const { findings, seen, stopped } = check(input, cfg);
  const notifications = [];

  // Being blind is a finding too, otherwise silence would look like health.
  state.blind = input.runs ? 0 : (state.blind || 0) + 1;
  seen.add('monitor');
  if (state.blind >= cfg.blindTicks) {
    findings.push({ family: 'monitor', key: 'monitor:blind', level: 3, title: 'Surveillance aveugle : GitHub illisible',
      cause: 'jeton expiré ou API GitHub en panne', action: 'vérifier le jeton du planificateur', since: iso, quick: true });
  }

  const say = (kind, inc) => {
    notifications.push({ kind, key: inc.key, level: inc.level, title: inc.title, cause: inc.cause, action: inc.action,
      since: inc.since, at: iso });
    state.history.unshift({ at: iso, kind, key: inc.key, level: inc.level, title: inc.title });
    state.history = state.history.slice(0, cfg.historyMax);
  };

  const present = new Set();
  for (const f of findings) {
    present.add(f.key);
    const inc = state.incidents[f.key] || { key: f.key, family: f.family, since: f.since, hits: 0, open: false };
    inc.hits += 1;
    inc.clean = 0;
    Object.assign(inc, { title: f.title, cause: f.cause, action: f.action, last: iso });
    inc.level = inc.escalated ? 1 : f.level;
    state.incidents[f.key] = inc;
    if (!inc.open) {
      if (f.quick || inc.hits >= cfg.confirm[f.level]) {
        Object.assign(inc, { open: true, opened: iso, notified: iso });
        say('open', inc);
      }
    } else if (inc.level === 2 && now - t(inc.opened) >= cfg.escalateH * H) {
      Object.assign(inc, { level: 1, escalated: true, notified: iso });
      say('escalate', inc);
    } else if (inc.level === 1 && now - t(inc.notified) >= cfg.remindH * H) {
      inc.notified = iso;
      say('remind', inc);
    }
  }

  for (const [key, inc] of Object.entries(state.incidents)) {
    if (present.has(key)) continue;
    // Not observed (GitHub or record unreadable): keep as is. Repeated failures
    // that turned into a stop are not solved either.
    if (!seen.has(inc.family) || (stopped && inc.family === 'runs')) continue;
    inc.clean = (inc.clean || 0) + 1;
    if (!inc.open) { delete state.incidents[key]; continue; }
    if (key === 'pipeline:stopped' || inc.clean >= cfg.clear) {
      say('resolve', inc);
      delete state.incidents[key];
    }
  }
  state.updated = iso;
  return { state, notifications, findings };
}

const KIND = { open: 'NOUVEAU', escalate: 'AGGRAVÉ', remind: 'RAPPEL', resolve: 'RÉSOLU' };
const LEVEL = { 1: 'incident technique', 2: 'divergence', 3: 'dégradation' };

export function render(n) {
  if (n.kind === 'resolve') return `[${KIND[n.kind]}] ${n.title}\nRetour à la normale, rien à faire.`;
  return `[${KIND[n.kind]} · niveau ${n.level}, ${LEVEL[n.level]}] ${n.title}\nCause probable : ${n.cause}\nÀ faire : ${n.action}\nDepuis : ${n.since}`;
}
