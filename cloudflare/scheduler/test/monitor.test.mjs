// Run: node --test cloudflare/scheduler/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { evaluate, emptyState, render, DEFAULTS } from '../src/monitor.js';
import { runMonitor } from '../src/monitor_io.js';

const H = 3600e3, T0 = Date.parse('2026-12-20T00:00:00Z');
const iso = (h) => new Date(T0 + h * H).toISOString();
const run = (h, conclusion = 'success', mins = 30, extra = {}) => ({ id: `r${h}`, status: 'completed', conclusion,
  created_at: iso(h), run_started_at: iso(h), updated_at: iso(h + mins / 60), ...extra });
const active = (h, status = 'in_progress') => ({ id: `a${h}`, status, conclusion: null, created_at: iso(h), run_started_at: iso(h) });
const channel = (c = {}) => ({ status: 'up_to_date', missing: [], source_errors: 0, cause: '', status_since: iso(0), ...c });
const late = (age, cause = '') => channel({ status: 'late', cause, missing: [{ id: 'v', status: 'ok', age_h: age }] });
const health = (h, channels = {}, extra = {}) => ({ generated_at: iso(h), scope: 'working', run: { id: 'x', published: true },
  last: {}, freshness: { n: 0 }, channels: { a: channel(), ...channels }, ...extra });

/** Plays observations every 30 min; `at(h)` gives {runs, deploys, health}. */
function play(from, to, at, cfg = {}) {
  let state = emptyState();
  const out = [];
  for (let h = from; h <= to; h += 0.5) {
    const r = evaluate({ now: T0 + h * H, ...at(h) }, state, { noSuccessH: 6, ...cfg });
    state = r.state;
    r.notifications.forEach((n) => out.push({ h, kind: n.kind, key: n.key, level: n.level, n }));
  }
  return { out, state, brief: out.map((o) => `${o.h} ${o.kind} ${o.key} ${o.level}`) };
}

test('healthy day: nothing', () => {
  const p = play(1, 30, (h) => ({ runs: [run(Math.floor(h / 4) * 4)], health: health(Math.floor(h / 4) * 4) }));
  assert.deepEqual(p.out, []);
});

test('no trigger at all: one alert at 6 h, one reminder a day, then back to normal', () => {
  const p = play(1, 40, (h) => ({ runs: h >= 38 ? [run(37), run(0)] : [run(0)], health: health(h >= 38 ? 37.5 : 0.5) }));
  assert.deepEqual(p.brief, ['7 open pipeline:stopped 1', '31 remind pipeline:stopped 1', '38 resolve pipeline:stopped 1']);
  assert.match(p.out[0].n.cause, /aucune exécution/);
});

test('repeated failures that become a stop are not announced as solved', () => {
  const p = play(3, 9, () => ({ runs: [run(2.5, 'failure'), run(2, 'failure'), run(1)] }));
  assert.deepEqual(p.brief, ['3.5 open pipeline:failing 1', '8 open pipeline:stopped 1']);
});

test('the threshold is a parameter (3 h after the new scheduler)', () => {
  const p = play(1, 6, () => ({ runs: [run(0)] }), { noSuccessH: 3 });
  assert.equal(p.brief[0], '4 open pipeline:stopped 1');
});

test('cause of a stop: failures, or a run that never ends', () => {
  const f = play(7, 7, () => ({ runs: [run(6, 'failure'), run(4, 'failure'), run(0)] }));
  assert.match(f.out[0].n.cause, /2 dernières exécutions ont échoué/);
  const s = play(7, 7, () => ({ runs: [active(1), run(0)] }));
  assert.match(s.out[0].n.cause, /tourne depuis 6 h/);
});

test('one failed run is not an incident, two are', () => {
  assert.deepEqual(play(3, 5, () => ({ runs: [run(2, 'failure'), run(1)] })).out, []);
  const p = play(3, 5, () => ({ runs: [run(2.5, 'failure'), run(2, 'failure'), run(1)] }));
  assert.deepEqual(p.brief, ['3.5 open pipeline:failing 1']);
});

test('a run red because of one channel has published the others', () => {
  const p = play(8, 9, () => ({ runs: [run(7, 'failure'), run(5, 'failure')],
    health: health(7, { b: channel({ status: 'channel_error', cause: 'other' }) }, { run: { id: 'r7', published: true } }) }));
  assert.deepEqual(p.brief, ['8.5 open channel:b 2']);
});

test('cancelled runs are ignored', () => {
  assert.deepEqual(play(3, 5, () => ({ runs: [run(2.5, 'cancelled'), run(2, 'cancelled'), run(1)] })).out, []);
});

test('a slow run is not stuck before 2.5 h', () => {
  const p = play(1, 5, () => ({ runs: [active(1), run(0)] }));
  assert.deepEqual(p.brief, ['4.5 open pipeline:stuck 1']);
});

test('a silent rav, an upcoming live and an unknown video never alert', () => {
  const quiet = { q: channel({ status: 'quiet', source_last: '2022-04-13T12:20:00Z' }),
    w: channel({ status: 'waiting', missing: [{ id: 'p', status: 'upcoming', age_h: 4900 }] }),
    u: channel({ status: 'pending', missing: [{ id: 'u', status: 'unknown', age_h: 800 }] }) };
  assert.deepEqual(play(1, 20, (h) => ({ runs: [run(h - 0.5)], health: health(h, quiet) })).out, []);
});

test('a course missing for 12 h: one level 2, escalated after 48 h, closed after the import', () => {
  const p = play(0, 70, (h) => ({ runs: [run(h - 0.6)], health: health(h, { b: h < 65 ? late(h, 'refused') : channel() }) }));
  assert.deepEqual(p.brief, ['13 open channel:b 2', '61 escalate channel:b 1', '65.5 resolve channel:b 1']);
  assert.match(p.out[0].n.title, /1 cours absent\(s\) de TTP depuis 13 h/);
});

test('the age of a missing course keeps growing between two records', () => {
  const p = play(1, 6, () => ({ runs: [run(5)], health: health(1, { b: late(9) }) }));
  assert.equal(p.brief[0], '5 open channel:b 2');
});

test('a channel that flickers does not alert', () => {
  const p = play(1, 20, (h) => ({ runs: [run(h - 0.6)], health: health(h, { b: h % 1 ? late(20) : channel() }) }));
  assert.deepEqual(p.out, []);
});

test('many channels: one grouped alert', () => {
  const four = Object.fromEntries(['b', 'c', 'd', 'e'].map((s) => [s, late(20)]));
  const p = play(1, 6, (h) => ({ runs: [run(h - 0.6)], health: health(h, four) }));
  assert.deepEqual(p.brief, ['1.5 open channels:many 2']);
});

test('while the pipeline is stopped, late channels are not notified', () => {
  const p = play(7, 30, () => ({ runs: [run(0)], health: health(0.5, { b: late(11) }) }));
  assert.deepEqual(p.brief, ['7 open pipeline:stopped 1']);
});

test('YouTube refused: level 1 with the cookies as the action', () => {
  const p = play(1, 2, (h) => ({ runs: [run(h - 0.6)], health: health(h, {}, { scope: 'general_incident', run: { id: 'x', published: true, auth_error: true } }) }));
  assert.equal(p.brief[0], '1.5 open youtube:general 1');
  assert.match(p.out[0].n.action, /cookies/);
});

test('courses imported but site not deployed', () => {
  const at = (h) => ({ runs: [run(h - 0.6)], deploys: [run(1)], health: health(h, {}, { last: { state_published: iso(5) } }) });
  assert.equal(play(5, 9, at).brief[0], '8 open site:not_deployed 1');
});

test('GitHub unreadable: says it is blind, closes nothing', () => {
  const p = play(7, 12, (h) => ({ runs: h < 8 || h >= 11 ? [run(0)] : null }));
  assert.deepEqual(p.brief, ['7 open pipeline:stopped 1', '9 open monitor:blind 3', '11.5 resolve monitor:blind 3']);
});

test('stale record: a level 3, and no conclusion on the channels', () => {
  const p = play(16, 20, (h) => ({ runs: [run(h - 0.6)], health: health(1, { b: late(20) }) }));
  assert.deepEqual(p.brief, ['17.5 open record:stale 3']);
});

test('freshness below target needs a sample', () => {
  const at = (n) => (h) => ({ runs: [run(h - 0.6)], health: health(h, {}, { freshness: { n, under_3h: 58 } }) });
  assert.deepEqual(play(1, 5, at(5)).out, []);
  assert.deepEqual(play(1, 5, at(200)).brief, ['2.5 open freshness:low 3']);
});

test('history is kept and bounded, state is not modified in place', () => {
  const frozen = Object.freeze(emptyState());
  const r = evaluate({ now: T0 + 7 * H, runs: [run(0)] }, frozen, { noSuccessH: 6, historyMax: 1 });
  assert.equal(r.state.history.length, 1);
  assert.equal(DEFAULTS.noSuccessH, 12);
});

test('messages name the cause and one action', () => {
  const [n] = play(7, 7, () => ({ runs: [run(0)] })).out;
  assert.match(render(n.n), /niveau 1, incident technique[\s\S]*Cause probable[\s\S]*À faire/);
});

test('the Worker monitor is off by default and only logs in simulation', async () => {
  const calls = [], lines = [];
  const store = new Map();
  const kv = { get: async (k) => JSON.parse(store.get(k) || 'null'), put: async (k, v) => store.set(k, v) };
  const fake = async (url, init = {}) => {
    calls.push([url, init.method || 'GET']);
    if (url.includes('health')) return Response.json(health(0));
    return Response.json({ workflow_runs: [run(0)] });
  };
  assert.equal(await runMonitor({ MONITOR_STATE: kv }, T0, fake), null);
  assert.equal(await runMonitor({ MONITOR_MODE: 'simulate' }, T0, fake), null);
  assert.equal(calls.length, 0);
  const env = { MONITOR_MODE: 'simulate', MONITOR_STATE: kv, HEALTH_URL: 'https://x.invalid/health.json', GH_TOKEN: 't', NO_SUCCESS_HOURS: '6' };
  const first = await runMonitor(env, T0 + 8 * H, fake, (l) => lines.push(l));
  const second = await runMonitor(env, T0 + 8.5 * H, fake, (l) => lines.push(l));
  assert.equal(first.length, 1);
  assert.equal(second.length, 0);
  assert.equal(lines.length, 1);
  assert.ok(calls.every(([, method]) => method === 'GET'));
});
