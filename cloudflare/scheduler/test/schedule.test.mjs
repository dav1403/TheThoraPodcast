// Run: node --test cloudflare/scheduler/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { decide, cadence } from '../src/schedule.js';
import worker, { JOBS, plan } from '../src/index.js';

const MIN = 60e3, NOW = Date.parse('2026-12-22T12:07:00Z');
const run = (ago, conclusion = 'success', status = 'completed', event = 'schedule') =>
  ({ id: ago, event, status, conclusion, created_at: new Date(NOW - ago * MIN).toISOString() });
const go = (runs, runsPerDay = 12, now = NOW) => decide({ now, runs, runsPerDay }).dispatch;

test('cadences: only the five allowed values', () => {
  assert.deepEqual([6, '16', 24, 48].map(cadence), [6, 16, 24, 48]);
  assert.deepEqual([undefined, '', '1000', 'x', 0, -5].map(cadence), [12, 12, 12, 12, 12, 12]);
});

test('starts when the last success is older than the interval, for each cadence', () => {
  for (const [n, min] of [[6, 240], [12, 120], [16, 90], [24, 60], [48, 30]]) {
    assert.equal(go([run(min)], n), true, `${n} due`);
    assert.equal(go([run(min - 6)], n), false, `${n} early`);
  }
});

test('any success counts: GitHub cron, manual, other scheduler', () => {
  for (const e of ['schedule', 'workflow_dispatch', 'workflow_run']) assert.equal(go([run(20, 'success', 'completed', e), run(300)]), false);
});

test('a run under way or queued is never doubled, even a very slow one', () => {
  for (const s of ['in_progress', 'queued', 'waiting', 'pending', 'requested']) assert.equal(go([run(10, null, s), run(300)]), false);
  assert.equal(go([run(170, null, 'in_progress'), run(300)], 48), false);
});

test('after a failure: retried within the hour, not hammered', () => {
  assert.equal(go([run(25, 'failure'), run(150)]), false);
  assert.equal(go([run(60, 'failure'), run(180)]), true);
  assert.equal(go([run(60, 'failure'), run(70)]), false);
});

test('a cancelled run counts for nothing', () => assert.equal(go([run(5, 'cancelled'), run(130)]), true));
test('after an interruption, the first tick starts a run', () => assert.equal(go([run(24 * 60)]), true));
test('no run at all: starts', () => assert.equal(go([]), true));

test('a missed trigger is made up at the next tick', () => {
  const runs = [run(0)];
  const starts = [30, 60, 90, 120, 150].filter((m) => go(runs, 12, NOW + m * MIN));
  assert.deepEqual(starts, [120, 150]);
});

test('GitHub list unreadable: fixed slots, the right number a day', () => {
  for (const n of [6, 12, 16, 24, 48]) {
    let k = 0;
    for (let i = 0; i < 48; i++) k += go(null, n, Date.parse('2026-12-22T00:07:00Z') + i * 30 * MIN);
    assert.equal(k, n);
  }
});

test('daylight saving nights change nothing', () => {
  for (const day of ['2027-03-26', '2027-03-28', '2026-10-25']) {
    const now = Date.parse(`${day}T01:07:00Z`);
    const at = (m) => ({ id: 1, status: 'completed', conclusion: 'success', created_at: new Date(now - m * MIN).toISOString() });
    assert.equal(decide({ now, runs: [at(120)], runsPerDay: 12 }).dispatch, true);
    assert.equal(decide({ now, runs: [at(60)], runsPerDay: 12 }).dispatch, false);
  }
});

test('a fixed-schedule job is not affected by the freshness rule', async () => {
  const [p] = await plan([{ ...JOBS[0], freshness: false }], NOW, {}, () => { throw new Error('no call expected'); });
  assert.equal(p.dispatch, true);
});

async function tick(env, runs) {
  const real = globalThis.fetch, posts = [];
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === 'POST') { posts.push(url); return new Response(null, { status: 204 }); }
    return Response.json({ workflow_runs: runs });
  };
  try { await worker.scheduled({ scheduledTime: NOW }, env, {}); } finally { globalThis.fetch = real; }
  return posts.length;
}

test('the Worker starts nothing unless SCHEDULER_MODE is "dispatch"', async () => {
  const due = [run(500)];
  assert.equal(await tick({ GH_TOKEN: 't' }, due), 0);
  assert.equal(await tick({ GH_TOKEN: 't', SCHEDULER_MODE: 'simulate' }, due), 0);
  assert.equal(await tick({ GH_TOKEN: 't', SCHEDULER_MODE: 'dispatch' }, due), 1);
  assert.equal(await tick({ GH_TOKEN: 't', SCHEDULER_MODE: 'dispatch' }, [run(10)]), 0);
});
