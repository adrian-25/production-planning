import { describe, expect, it } from 'vitest';
import { JOB_DONE, JOB_QUEUED, RUNS } from '../test/fixtures';
import { groupRuns, isJobActive, jobRunIds, runDisplayName, runOptionLabel } from './runs';

describe('run helpers', () => {
  it('strips the preview suffix for display', () => {
    expect(runDisplayName('syn_prev[preview]')).toBe('syn_prev');
    expect(runDisplayName('nov_reference')).toBe('nov_reference');
  });
  it('groups the API list by run name and keeps the modes', () => {
    const groups = groupRuns(RUNS);
    expect(groups).toHaveLength(2);
    expect(groups[0]?.modes.map((m) => m.mode)).toEqual(['unconstrained', 'constrained']);
    expect(groups[1]).toMatchObject({ displayName: 'syn_prev', kind: 'preview', seconds: 13 });
  });
  it('finds the run ids a job produced', () => {
    expect(jobRunIds(JOB_QUEUED).map((r) => r.run)).toEqual(['run_a/unconstrained', 'run_a/constrained']);
    expect(jobRunIds(JOB_DONE).map((r) => r.run)).toEqual(['run_b[preview]/constrained']);
  });
  it('knows which jobs are still active', () => {
    expect(isJobActive(JOB_QUEUED)).toBe(true);
    expect(isJobActive(JOB_DONE)).toBe(false);
  });
  it('labels run options', () => {
    expect(runOptionLabel(RUNS[2]!)).toBe('syn_prev, Constrained (preview)');
    expect(runOptionLabel(RUNS[0]!)).toBe('nov_reference, Unconstrained');
  });
});
