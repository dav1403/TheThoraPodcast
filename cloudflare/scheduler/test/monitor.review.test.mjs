// Independent review (TTP-04-B): wrong answers of GitHub or of the KV store.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { evaluate, emptyState } from '../src/monitor.js';
import { runMonitor, listRuns } from '../src/monitor_io.js';

const H = 3600e3, NOW = Date.parse('2026-12-22T12:07:00Z');
const run = (h, conclusion = 'success', status = 'completed') => ({ id: h, status, conclusion,
  created_at: new Date(NOW - h * H).toISOString(), updated_at: new Date(NOW - h * H + H / 2).toISOString() });

test('empty or outdated list: neither alert nor "back to normal", then blind', () => {
  let r = evaluate({ now: NOW, runs: [run(1)] }, emptyState());
  for (const bad of [[], [run(900)]]) {
    let s = r.state, out = [];
    for (let i = 1; i <= 3; i++) { const e = evaluate({ now: NOW + i * H / 2, runs: bad }, s); s = e.state; out.push(...e.notifications); }
    assert.deepEqual(out.map((n) => n.key), ['monitor:blind']);
  }
  const open = evaluate({ now: NOW, runs: [run(20)] }, emptyState());
  assert.equal(open.notifications[0].key, 'pipeline:stopped');
  assert.deepEqual(evaluate({ now: NOW + H, runs: [] }, open.state).notifications, []);
});

test('KV store unreadable: nothing evaluated, memory left alone', async () => {
  let writes = 0;
  const env = { MONITOR_MODE: 'simulate', MONITOR_STATE: { get: async () => { throw new Error('down'); }, put: async () => { writes++; } } };
  assert.equal(await runMonitor(env, NOW, async () => Response.json({ workflow_runs: [run(20)] }), () => {}), null);
  assert.equal(writes, 0);
  env.MONITOR_STATE.get = async () => null;
  assert.equal((await runMonitor(env, NOW, async () => Response.json({ workflow_runs: [run(20)] }), () => {})).length, 1);
});

test('runs of other branches are left out', async () => {
  const list = [{ ...run(1), head_branch: 'x' }, { ...run(2), head_branch: 'main' }];
  assert.deepEqual((await listRuns('w.yml', '', async () => Response.json({ workflow_runs: list }))).map((r) => r.id), [2]);
});

