/*
 * Kind: helper
 * Purpose: the four steps of the guided flow, in order: upload and check an input, run the solver, read the plan (with the assistant),
 *          and test a what-if with approval and before/after. The other screens are History.
 * Used by: FlowStepper, FlowNext, NavBar.
 */
export interface FlowStep {
  n: 1 | 2 | 3 | 4;
  label: string;
  to: string;
}

export const FLOW_STEPS: readonly FlowStep[] = [
  { n: 1, label: 'Upload and check', to: '/inputs' },
  { n: 2, label: 'Run', to: '/start' },
  { n: 3, label: 'Plan', to: '/run' },
  { n: 4, label: 'What-if', to: '/whatif' },
];

export const HISTORY_LINKS = [
  { to: '/runs', label: 'Runs' },
  { to: '/compare', label: 'Compare' },
  { to: '/changes', label: 'Changes' },
  { to: '/approvals', label: 'Approvals' },
  { to: '/audit', label: 'Audit' },
] as const;

export function stepOf(pathname: string): FlowStep | undefined {
  return FLOW_STEPS.find((s) => pathname === s.to || pathname.startsWith(`${s.to}/`));
}
