/*
 * Kind: library (pure functions and lookup tables)
 * Purpose: turns raw API values (enums, codes) into words a planner reads. Raw enum values are never shown.
 * Used by: every screen that shows a status, mode, role or code.
 */

export type Tone = 'success' | 'warning' | 'danger' | 'neutral';

/** Fallback for an unknown value: "approval_decision" -> "Approval decision". */
export function humanize(value: string): string {
  const spaced = value.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1).toLowerCase() : '';
}

function lookup(table: Record<string, string>, value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  return table[value] ?? humanize(value);
}

function tone(table: Record<string, Tone>, value: string): Tone {
  return table[value] ?? 'neutral';
}

const MODE: Record<string, string> = {
  both: 'Both (Unconstrained and Constrained)',
  constrained: 'Constrained',
  unconstrained: 'Unconstrained',
  CONSTRAINED: 'Constrained',
  UNCONSTRAINED: 'Unconstrained',
};
export const modeLabel = (v: string | null | undefined): string => lookup(MODE, v);

const JOB_STATUS: Record<string, string> = { queued: 'Queued', running: 'Running', done: 'Finished', failed: 'Failed' };
export const jobStatusLabel = (v: string): string => lookup(JOB_STATUS, v);
export const jobStatusTone = (v: string): Tone => tone({ done: 'success', failed: 'danger', running: 'warning' }, v);

const STATUS: Record<string, string> = {
  pending: 'Waiting for approval',
  awaiting_approval: 'Waiting for approval',
  applied: 'Applied',
  rejected: 'Rejected',
  declined: 'Declined',
  approved: 'Approved',
  expired: 'Expired',
};
export const statusLabel = (v: string | null | undefined): string => lookup(STATUS, v);
export const statusTone = (v: string): Tone =>
  tone({ applied: 'success', approved: 'success', rejected: 'danger', declined: 'danger', expired: 'danger', pending: 'warning', awaiting_approval: 'warning' }, v);

const CHECK: Record<string, string> = { PASS: 'Passed', REVIEW: 'Needs review', FAIL: 'Failed', NOT_TESTED_INPUT_MISSING: 'Not tested (input missing)' };
export const checkLabel = (v: string | null | undefined): string => lookup(CHECK, v);
export const checkTone = (v: string): Tone => tone({ PASS: 'success', REVIEW: 'warning', FAIL: 'danger' }, v);

const SEVERITY: Record<string, string> = { ERROR: 'Error', WARN: 'Warning', INFO: 'Note' };
export const severityLabel = (v: string): string => lookup(SEVERITY, v);
export const severityTone = (v: string): Tone => tone({ ERROR: 'danger', WARN: 'warning' }, v);

const SOURCE: Record<string, string> = {
  user_stated: 'Stated by the user',
  psi: 'PSI file',
  planner_decision: 'Planner decision',
  ui: 'Planner request',
  assistant: 'Assistant',
};
export const sourceLabel = (v: string | null | undefined): string => lookup(SOURCE, v);

const ORIGIN: Record<string, string> = { fixture: 'Sample file', upload: 'Uploaded', versioned: 'New version after a change' };
export const originLabel = (v: string | null | undefined): string => lookup(ORIGIN, v);

const ROLE: Record<string, string> = { viewer: 'Viewer', planner: 'Planner', approver: 'Approver' };
export const roleLabel = (v: string | null | undefined): string => lookup(ROLE, v);

const APPROVAL_KIND: Record<string, string> = { apply_changes: 'Apply a change to an input', run_solver: 'Start a solver run' };
export const approvalKindLabel = (v: string): string => lookup(APPROVAL_KIND, v);

/** The permission an approver needs to decide each kind of request (mirrors the API). */
export const APPROVAL_PERMISSION: Record<string, string> = { apply_changes: 'apply_changes', run_solver: 'run_solver' };

const CAUSE: Record<string, string> = {
  lost_rm_pm: 'Lost: RM/PM shortage',
  lost_capacity: 'Lost: no capacity',
  lost_data_other: 'Lost: data gap or not planned',
};
export const causeLabel = (v: string): string => lookup(CAUSE, v);

const PRIORITY: Record<string, string> = { P1: 'P1 (must fix)', P2: 'P2 (should fix)', P3: 'P3 (for information)' };
export const priorityLabel = (v: string): string => lookup(PRIORITY, v);

const AUDIT_EVENT: Record<string, string> = {
  approval_decision: 'Approval decided',
  approval_requested: 'Approval requested',
  approval_expired: 'Approval expired',
  run_requested: 'Run requested',
  download_output: 'Output downloaded',
  upload_input: 'Input uploaded',
  refuse: 'Refused',
};
export const auditEventLabel = (v: string): string => lookup(AUDIT_EVENT, v);

export const PREVIEW_LABEL = 'Preview (summary only, no workbook, no cause buckets)';
export const SYNTHETIC_LABEL = 'SYNTHETIC test data';

export function isSyntheticName(name: string): boolean {
  return name.toUpperCase().startsWith('SYNTHETIC');
}

const MATERIAL_SHEET = /^(Material_|Component_Traceability)/;
export function isMaterialSheet(sheet: string): boolean {
  return MATERIAL_SHEET.test(sheet);
}

/** The three loss buckets. In the app they are greyscale; the names carry the meaning (the solver's Excel Dashboard colours them orange, purple and rose). */
export type LossBucket = 'rm_pm' | 'capacity' | 'data';

export const LOSS_BUCKET_NAME: Record<LossBucket, string> = { rm_pm: 'RM/PM shortage', capacity: 'No capacity', data: 'Data gap or not planned' };

/** Bucket of a cause key from the run summary (lost_rm_pm ...). */
export function bucketOfCause(key: string): LossBucket | null {
  return key === 'lost_rm_pm' ? 'rm_pm' : key === 'lost_capacity' ? 'capacity' : key === 'lost_data_other' ? 'data' : null;
}

/** Bucket of the text in the Loss_Explainer "Bucket" column (SUPPLY and ALLOCATION are RM/PM; CAPACITY; DATA). */
export function bucketOfText(text: unknown): LossBucket | null {
  if (typeof text !== 'string') return null;
  if (/^(SUPPLY|ALLOCATION)\b/.test(text)) return 'rm_pm';
  if (/^CAPACITY\b/.test(text)) return 'capacity';
  if (/^DATA\b/.test(text)) return 'data';
  return null;
}
