/**
 * Reads what monitor.js needs and keeps its state. SIMULATION ONLY: the single
 * output is the Worker log. There is deliberately no mail, no GitHub issue and
 * no other channel in this file; adding one is a separate, approved change.
 *
 * MONITOR_MODE   "off" (default) | "simulate"
 * HEALTH_URL     public address of the health record
 * MONITOR_STATE  KV binding (get/put). Without it nothing runs: with no memory
 *                every tick would announce the same incident again.
 */
import { evaluate, render, emptyState } from './monitor.js';

const API = 'https://api.github.com/repos/dav1403/TheThoraPodcast/actions/workflows/';
const FIELDS = ['id', 'event', 'status', 'conclusion', 'created_at', 'run_started_at', 'updated_at'];

export async function listRuns(workflow, token, fetchImpl = fetch, perPage = 30) {
  const headers = { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'ttp-scheduler' };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetchImpl(`${API}${workflow}/runs?branch=main&per_page=${perPage}`, { headers });
  if (res.status !== 200) throw new Error(`runs of ${workflow}: HTTP ${res.status}`);
  const body = await res.json();
  return body.workflow_runs.map((r) => Object.fromEntries(FIELDS.map((k) => [k, r[k]])));
}

async function orNull(promise, label) {
  try { return await promise; } catch (e) { console.error(`monitor: ${label} unreadable (${e.message})`); return null; }
}

async function readHealth(url, fetchImpl) {
  const res = await fetchImpl(url, { headers: { 'User-Agent': 'ttp-scheduler' } });
  if (res.status !== 200) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function runMonitor(env, now, fetchImpl = fetch, log = console.log) {
  if (env.MONITOR_MODE !== 'simulate' || !env.MONITOR_STATE) return null;
  const [runs, deploys, health, saved] = await Promise.all([
    orNull(listRuns('repair_missing_audio.yml', env.GH_TOKEN, fetchImpl), 'pipeline runs'),
    orNull(listRuns('deploy-site.yml', env.GH_TOKEN, fetchImpl, 10), 'site deployments'),
    env.HEALTH_URL ? orNull(readHealth(env.HEALTH_URL, fetchImpl), 'health record') : null,
    orNull(env.MONITOR_STATE.get('state', 'json'), 'state'),
  ]);
  const { state, notifications } = evaluate({ now, runs, deploys, health }, saved || emptyState(),
    env.NO_SUCCESS_HOURS ? { noSuccessH: Number(env.NO_SUCCESS_HOURS) } : {});
  await env.MONITOR_STATE.put('state', JSON.stringify(state));
  for (const n of notifications) log(`SIMULATED ALERT\n${render(n)}`);
  return notifications;
}
