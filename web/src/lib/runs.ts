/*
 * Kind: library (pure functions)
 * Purpose: helpers for run names. The API lists one entry per run name and mode ("name/mode", previews are "name[preview]/mode");
 *          the screens group them by name and show the name without the technical suffix.
 * Used by: RunsScreen, JobsTable, CompareScreen, RunDetailScreen.
 */
import type { Job, RunEntry } from '../api/types';

export const PREVIEW_SUFFIX = '[preview]';

export function runDisplayName(name: string): string {
  return name.endsWith(PREVIEW_SUFFIX) ? name.slice(0, -PREVIEW_SUFFIX.length) : name;
}

export interface RunGroup {
  name: string;
  displayName: string;
  kind: 'full' | 'preview';
  input: string | null;
  seconds: number | null;
  modes: { mode: string; run: string }[];
}

/** One row per run name, with a link per mode. Order of first appearance is kept. */
export function groupRuns(runs: RunEntry[]): RunGroup[] {
  const groups = new Map<string, RunGroup>();
  for (const r of runs) {
    const existing = groups.get(r.name);
    if (existing) {
      existing.modes.push({ mode: r.mode, run: r.run });
    } else {
      groups.set(r.name, { name: r.name, displayName: runDisplayName(r.name), kind: r.kind, input: r.input, seconds: r.seconds, modes: [{ mode: r.mode, run: r.run }] });
    }
  }
  return [...groups.values()];
}

/** Run ids a finished job produced ("both" produces two). */
export function jobRunIds(job: Job): { mode: string; run: string }[] {
  const name = job.params.name + (job.params.preview ? PREVIEW_SUFFIX : '');
  const modes = job.params.mode === 'both' ? ['unconstrained', 'constrained'] : [job.params.mode];
  return modes.map((mode) => ({ mode, run: `${name}/${mode}` }));
}

export function isJobActive(job: Job): boolean {
  return job.status === 'queued' || job.status === 'running';
}

export function runOptionLabel(r: RunEntry): string {
  return `${runDisplayName(r.name)}, ${r.mode === 'constrained' ? 'Constrained' : 'Unconstrained'}${r.kind === 'preview' ? ' (preview)' : ''}`;
}
