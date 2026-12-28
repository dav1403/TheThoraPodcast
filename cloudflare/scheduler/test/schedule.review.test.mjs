// Independent review (TTP-04-B): wrong answers of GitHub, runs that never end.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { decide } from '../src/schedule.js';
import { dispatch, JOBS } from '../src/index.js';

const H = 3600e3, NOW = Date.parse('2026-12-22T12:07:00Z');
const run = (h, conclusion = 'success', status = 'completed') => ({ id: h, status, conclusion,
  created_at: new Date(NOW - h * H).toISOString(), updated_at: new Date(NOW - h * H + H / 2).toISOString() });
const go = (runs, now = NOW) => decide({ now, runs, runsPerDay: 12 }).dispatch;

test('a run GitHub never closes does not stop the pipeline for ever', () => {
  assert.equal(go([run(5, null, 'queued'), run(6)]), false);
  assert.equal(go([run(30, null, 'queued'), run(31)]), true);
  assert.equal(go([run(30, null, 'in_progress'), run(1)]), false);
});

test('a list weeks old is not trusted: fixed slots, not a start at every tick', () => {
  let n = 0;
  for (let i = 0; i < 48; i++) n += go([run(900)], NOW + i * H / 2);
  assert.equal(n, 12);
});

test('a lasting failure keeps the normal cadence', () => {
  let runs = [run(3)], n = 0;
  for (let i = 0; i < 96; i++) {
    const now = NOW + i * H / 2;
    if (go(runs, now)) { n++; runs = [{ id: `x${i}`, status: 'completed', conclusion: 'failure', created_at: new Date(now).toISOString() }, ...runs]; }
  }
  assert.ok(n >= 24 && n <= 26, `${n} starts in 2 days`);
});

test('a dispatch answered 200 with a run id is a success', async () => {
  assert.equal(await dispatch(JOBS[0], 't', async () => Response.json({ workflow_run_id: 1 })), 200);
  await assert.rejects(dispatch(JOBS[0], 't', async () => new Response('no', { status: 403 })));
});
