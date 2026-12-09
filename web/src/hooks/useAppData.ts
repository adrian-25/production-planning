/*
 * Kind: hook + context
 * Purpose: data every signed-in screen shares: the policy (material banner text, self-approval rule), the pending approvals,
 *          polled once every 3 seconds for the whole app (navigation badge, Approvals screen and assistant cards read the same list),
 *          and the solver jobs (run status bar and Runs screen).
 * Used by: AppDataProvider (supplies it), AppShell, Approvals screen, assistant sidebar, run and compare screens.
 */
import { createContext, useContext } from 'react';
import type { Approval, Job, Policy } from '../api/types';
import type { QueryState } from './useQuery';

/** Used until /policy answers, so a material view never appears without its banner. */
export const MATERIAL_BANNER_FALLBACK = 'Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN';

export interface AppData {
  policy: Policy | null;
  materialBanner: string;
  approvals: Approval[];
  approvalsLoading: boolean;
  refreshApprovals: () => Promise<void>;
  /** The solver job list. Polled for the whole app, so the Runs screen and the run status bar read the same data. */
  jobs: QueryState<Job[]>;
  /** Jobs that are queued or running right now. */
  activeJobs: Job[];
}

export const AppDataContext = createContext<AppData | null>(null);

export function useAppData(): AppData {
  const ctx = useContext(AppDataContext);
  if (!ctx) throw new Error('useAppData must be used inside <AppDataProvider>');
  return ctx;
}
