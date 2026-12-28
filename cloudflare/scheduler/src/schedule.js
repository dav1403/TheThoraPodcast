/**
 * When should the external scheduler start the pipeline? Pure rule, no I/O.
 *
 * The Worker wakes up every 30 min and starts a run only if none succeeded, or
 * is under way, within the wanted interval. So:
 *  - a run started by GitHub's own cron, by hand or by another workflow counts:
 *    no useless duplicate, and GitHub's crons can stay as the backup;
 *  - a lost trigger is made up for 30 min later, not at the next slot;
 *  - changing the cadence is one variable, with no cron to edit;
 *  - everything is elapsed time in UTC: no time zone, no daylight saving.
 *
 * Two starts at the same second remain possible (GitHub's cron fires during the
 * decision). They are harmless: the workflow's concurrency group runs one at a
 * time, the state lease protects the state, and the second one finds the courses
 * already imported.
 */

const MIN = 60e3;
export const TICK_MIN = 30;                       // period of the cron trigger
export const CADENCES = [6, 12, 16, 24, 48];      // runs per day
export const DEFAULT_CADENCE = 12;
const TOLERANCE_MIN = 5;                          // a tick a little early still counts
const RETRY_MIN = 55;                             // after a failed run

export function cadence(value) {
  const n = Number(value);
  return CADENCES.includes(n) ? n : DEFAULT_CADENCE;
}

/** @returns {{dispatch: boolean, reason: string}} */
export function decide({ now, runs, runsPerDay }) {
  const interval = 1440 / cadence(runsPerDay);
  if (!runs) {
    // GitHub's list cannot be read: fixed slots, rather than nothing.
    const due = Math.floor(now / MIN / interval) !== Math.floor((now / MIN - TICK_MIN) / interval);
    return { dispatch: due, reason: due ? 'list unreadable: fixed slot' : 'list unreadable: not a slot' };
  }
  const active = runs.find((r) => r.status !== 'completed');
  if (active) return { dispatch: false, reason: `run ${active.id} ${active.status}` };
  const age = (r) => (now - Date.parse(r.created_at)) / MIN;
  const done = runs.filter((r) => !['cancelled', 'skipped'].includes(r.conclusion)).sort((a, b) => age(a) - age(b));
  const last = done[0];
  // A run stopped early by the gate is a success: it has checked every channel.
  const lastOk = done.find((r) => r.conclusion === 'success');
  if (lastOk && age(lastOk) < interval - TOLERANCE_MIN) {
    return { dispatch: false, reason: `last success started ${Math.round(age(lastOk))} min ago` };
  }
  if (last && last !== lastOk && age(last) < Math.min(RETRY_MIN, interval - TOLERANCE_MIN)) {
    return { dispatch: false, reason: `failed ${Math.round(age(last))} min ago: retry later` };
  }
  return { dispatch: true, reason: lastOk ? `no success started for ${Math.round(age(lastOk))} min` : 'no recent success' };
}
