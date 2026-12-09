/*
 * Kind: component
 * Purpose: what a queued or running job is doing right now: the stage the solver reported and how long it has been running.
 *          A full run takes about 6 to 7 minutes, so this is what tells the planner it is working and not stuck.
 * Used by: JobsTable, RunStatusBar.
 */
import type { Job } from '../api/types';
import { useNow } from '../hooks/useNow';
import { formatDuration, parseServerTime } from '../lib/format';

/** Seconds since the job started (or was queued, if it has not started). Null when the times are unreadable. */
export function elapsedSeconds(job: Job, now: number): number | null {
  const from = parseServerTime(job.started ?? job.created);
  return from === null ? null : Math.max(0, Math.round((now - from.getTime()) / 1000));
}

export function JobProgress({ job }: { job: Job }) {
  const active = job.status === 'queued' || job.status === 'running';
  const now = useNow(active);
  const secs = elapsedSeconds(job, now);
  const stage = job.status === 'queued' ? 'Waiting for the worker to pick it up' : (job.progress ?? 'Starting');
  const time = secs === null ? '' : job.status === 'queued' ? `queued ${formatDuration(secs)}` : `running ${formatDuration(secs)}`;
  return (
    <span data-testid="job-progress" title={job.id}>
      {stage}
      {time ? <span className="job-progress__time"> ({time})</span> : null}
    </span>
  );
}
