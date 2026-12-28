/**
 * TTP scheduler — Cloudflare Worker (Free plan).
 *
 * Why: GitHub delays then drops most scheduled runs of this repository (Update
 * Podcast Feeds ran 4-6 times a day out of 48 between 21/11 and 09/12/2026, up to
 * ~7 h between two runs). A Cloudflare Cron Trigger is punctual; it only asks
 * GitHub to start the workflow (workflow_dispatch), which GitHub does at once.
 * The heavy work (yt-dlp, ffmpeg) stays on GitHub Actions: it cannot run on a
 * Worker (10 ms CPU per cron invocation on the Free plan).
 *
 * Each JOB says which workflow to start and at which UTC minutes/hours. One cron
 * trigger (every 30 min, see wrangler.toml) drives them all, so the Free plan's
 * 5 cron triggers per account are not used up. A job with `freshness` is started
 * only when no recent run did the work (schedule.js, RUNS_PER_DAY).
 *
 * SCHEDULER_MODE = "simulate" (default): decisions are logged, nothing is
 * started. "dispatch" starts the workflows.
 *
 * Secret: GH_TOKEN — fine-grained GitHub token, repository TheThoraPodcast only,
 * permission "Actions: Read and write". Set by .github/workflows/deploy-cloudflare-scheduler.yml.
 */

import { runMonitor, listRuns } from './monitor_io.js';
import { cadence, decide } from './schedule.js';

const REPO = 'dav1403/TheThoraPodcast';
const REF = 'main';

// match(d) receives the scheduled time (UTC Date) and says whether the job is due.
export const JOBS = [
  {
    name: 'Update Podcast Feeds',
    workflow: 'repair_missing_audio.yml',
    // scheduled=true: the pipeline gate treats this as a scheduled run and stops
    // in ~30 s when there is nothing new (see scripts/pipeline_gate.py gate_event).
    inputs: { reason: 'cloudflare-scheduler', scheduled: 'true' },
    match: () => true, // looked at on every invocation, i.e. every 30 min
    freshness: true,
  },
];

export function dueJobs(date, jobs = JOBS) {
  return jobs.filter((j) => j.match(date));
}

export async function dispatch(job, token, fetchImpl = fetch) {
  const url = `https://api.github.com/repos/${REPO}/actions/workflows/${job.workflow}/dispatches`;
  const res = await fetchImpl(url, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'ttp-scheduler',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ ref: REF, inputs: job.inputs || {} }),
  });
  // 204 No Content, or 200 with the run id on recent API versions.
  if (res.status !== 204 && res.status !== 200) {
    const text = await res.text().catch(() => '');
    throw new Error(`${job.name}: HTTP ${res.status} ${text.slice(0, 300)}`);
  }
  return res.status;
}

/** Which of the due jobs to start now, with the reason. */
export async function plan(jobs, now, env, fetchImpl = fetch) {
  return Promise.all(jobs.map(async (job) => {
    if (!job.freshness) return { job, dispatch: true, reason: 'fixed schedule' };
    let runs = null;
    try { runs = await listRuns(job.workflow, env.GH_TOKEN, fetchImpl); } catch (e) { console.error(`plan: ${e.message}`); }
    return { job, ...decide({ now, runs, runsPerDay: cadence(env.RUNS_PER_DAY) }) };
  }));
}

export default {
  async scheduled(event, env, ctx) {
    // Observes and logs only (off by default); never prevents a dispatch.
    try { await runMonitor(env, event.scheduledTime); } catch (e) { console.error(`monitor: ${e.message}`); }
    if (!env.GH_TOKEN) {
      console.error('GH_TOKEN secret missing: nothing dispatched');
      return;
    }
    const date = new Date(event.scheduledTime);
    const plans = await plan(dueJobs(date), event.scheduledTime, env);
    const live = env.SCHEDULER_MODE === 'dispatch';
    plans.forEach((p) => console.log(`${live ? '' : '[simulation] '}${p.dispatch ? 'start' : 'wait'}: ${p.job.name} (${p.reason})`));
    if (!live) return;
    const jobs = plans.filter((p) => p.dispatch).map((p) => p.job);
    const results = await Promise.allSettled(jobs.map((j) => dispatch(j, env.GH_TOKEN)));
    results.forEach((r, i) => {
      if (r.status === 'fulfilled') console.log(`dispatched: ${jobs[i].name}`);
      else console.error(`FAILED: ${r.reason && r.reason.message}`);
    });
    // A failure makes the invocation show as an error in the Cloudflare dashboard
    // (Workers > ttp-scheduler > Logs / Cron events).
    if (results.some((r) => r.status === 'rejected')) throw new Error('at least one dispatch failed');
  },

  async fetch() {
    return new Response('ttp-scheduler: cron only\n', { status: 404 });
  },
};
