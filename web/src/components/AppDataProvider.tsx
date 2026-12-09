/*
 * Kind: component (context provider)
 * Purpose: loads the policy once and polls pending approvals every 3 seconds and the solver job list (every 3 seconds while a job
 *          is queued or running, every 15 seconds otherwise) while a user is signed in. Tells the user when a run finishes or fails.
 * Used by: AppShell.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api } from '../api/endpoints';
import { AppDataContext, MATERIAL_BANNER_FALLBACK, type AppData } from '../hooks/useAppData';
import { useQuery } from '../hooks/useQuery';
import { isJobActive, runDisplayName } from '../lib/runs';
import { useToast } from '../ui';

export const APPROVAL_POLL_MS = 3000;
export const JOB_POLL_ACTIVE_MS = 3000;
export const JOB_POLL_IDLE_MS = 15000;

export function AppDataProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const policy = useQuery('policy', api.policy, { silent: true });
  const approvals = useQuery('approvals', () => api.listApprovals('pending'), { refetchMs: APPROVAL_POLL_MS });
  const [jobPollMs, setJobPollMs] = useState(JOB_POLL_IDLE_MS);
  const jobs = useQuery('jobs', api.listJobs, { refetchMs: jobPollMs, silent: true });

  const activeJobs = useMemo(() => (jobs.data ?? []).filter(isJobActive), [jobs.data]);
  const hasActive = activeJobs.length > 0;
  const seen = useRef<Map<string, string> | null>(null);

  useEffect(() => {
    setJobPollMs(hasActive ? JOB_POLL_ACTIVE_MS : JOB_POLL_IDLE_MS);
  }, [hasActive]);

  // A toast when a job that was active on the last poll is now done or failed. The first load only records the state, so opening
  // the app never announces old jobs.
  useEffect(() => {
    if (jobs.data === null) return;
    const now = new Map(jobs.data.map((j) => [j.id, j.status]));
    const before = seen.current;
    seen.current = now;
    if (before === null) return;
    for (const j of jobs.data) {
      const was = before.get(j.id);
      if (was !== 'queued' && was !== 'running') continue;
      if (j.status === 'done') toast.success(`Run ${runDisplayName(j.params.name)} finished. Open it from the Runs screen.`);
      else if (j.status === 'failed') toast.error(`Run ${runDisplayName(j.params.name)} failed. ${j.error ?? ''}`.trim());
    }
  }, [jobs.data, toast]);

  const value = useMemo<AppData>(
    () => ({
      policy: policy.data,
      materialBanner: policy.data?.material_banner ?? MATERIAL_BANNER_FALLBACK,
      approvals: approvals.data ?? [],
      approvalsLoading: approvals.loading,
      refreshApprovals: approvals.reload,
      jobs,
      activeJobs,
    }),
    [policy.data, approvals.data, approvals.loading, approvals.reload, jobs, activeJobs],
  );

  return <AppDataContext.Provider value={value}>{children}</AppDataContext.Provider>;
}
