// Run: node --test cloudflare/scheduler/test/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import worker, { JOBS, dueJobs, dispatch } from '../src/index.js';

test('the pipeline job is due at every invocation and asks for a gated run', () => {
  const due = dueJobs(new Date('2026-12-13T08:37:00Z'));
  const feeds = due.find((j) => j.workflow === 'repair_missing_audio.yml');
  assert.ok(feeds);
  assert.equal(feeds.inputs.scheduled, 'true');
});

test('dispatch posts to the workflow on main with the inputs', async () => {
  let seen;
  const fake = async (url, init) => { seen = { url, init }; return new Response(null, { status: 204 }); };
  await dispatch(JOBS[0], 'tok', fake);
  assert.equal(seen.url, 'https://api.github.com/repos/dav1403/TheThoraPodcast/actions/workflows/repair_missing_audio.yml/dispatches');
  assert.equal(seen.init.headers.Authorization, 'Bearer tok');
  assert.deepEqual(JSON.parse(seen.init.body), { ref: 'main', inputs: JOBS[0].inputs });
});

test('dispatch fails loudly on anything but 204', async () => {
  const fake = async () => new Response('Bad credentials', { status: 401 });
  await assert.rejects(dispatch(JOBS[0], 'tok', fake), /HTTP 401 Bad credentials/);
});

test('scheduled() dispatches nothing and does not throw without the secret', async () => {
  await worker.scheduled({ scheduledTime: Date.now() }, {}, {});
});
