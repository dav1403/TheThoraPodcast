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
const RETRY_MIN = 55;                             // after ONE failed run
const ACTIVE_MAX_MIN = 7 * 60;                    // job limit 190 min + as much waiting in the queue
const STALE_LIST_MIN = 3 * 1440;                  // GitHub sometimes serves a list that is weeks old

export function cadence(value) {
  const n = Number(value);
  return CADENCES.includes(n) ? n : DEFAULT_CADENCE;
}

/** @returns {{dispatch: boolean, reason: string}} */
export function decide({ now, runs, runsPerDay }) {
  const interval = 1440 / cadence(runsPerDay);
  const age = (r) => (now - Date.parse(r.created_at)) / MIN;
  if (!runs || (runs.length && Math.min(...runs.map(age)) > STALE_LIST_MIN)) {
    // GitHub's list cannot be read or trusted: fixed slots, rather than nothing.
    const due = Math.floor(now / MIN / interval) !== Math.floor((now / MIN - TICK_MIN) / interval);
    return { dispatch: due, reason: due ? 'list unreadable: fixed slot' : 'list unreadable: not a slot' };
  }
  // A run GitHub never closes must not stop the pipeline for ever.
  const active = runs.find((r) => r.status !== 'completed' && age(r) < ACTIVE_MAX_MIN);
  if (active) return { dispatch: false, reason: `run ${active.id} ${active.status}` };
  const done = runs.filter((r) => r.status === 'completed' && !['cancelled', 'skipped'].includes(r.conclusion)).sort((a, b) => age(a) - age(b));
  const last = done[0];
  // A run stopped early by the gate is a success: it has checked every channel.
  const lastOk = done.find((r) => r.conclusion === 'success');
  if (lastOk && age(lastOk) < interval - TOLERANCE_MIN) {
    return { dispatch: false, reason: `last success started ${Math.round(age(lastOk))} min ago` };
  }
  // One failure: retried within the hour. Several in a row: a lasting cause (one
  // broken channel, YouTube refusing): normal cadence, or it would double.
  const lasting = done.length > 1 && done[0] !== lastOk && done[1] !== lastOk;
  const wait = lasting ? interval - TOLERANCE_MIN : Math.min(RETRY_MIN, interval - TOLERANCE_MIN);
  if (last && last !== lastOk && age(last) < wait) {
    return { dispatch: false, reason: `failed ${Math.round(age(last))} min ago: retry later` };
  }
  return { dispatch: true, reason: lastOk ? `no success started for ${Math.round(age(lastOk))} min` : 'no recent success' };
}
