/*
 * Kind: types only
 * Purpose: shapes of the API responses this front end reads (taken from the real JSON; fields the API may leave null are typed so).
 * Used by: api/endpoints and every screen.
 */

export type Role = 'viewer' | 'planner' | 'approver';
export type PlanMode = 'CONSTRAINED' | 'UNCONSTRAINED';
export type RunMode = 'both' | 'constrained' | 'unconstrained';

export interface Me {
  username: string;
  display_name: string;
  role: Role;
  permissions: string[];
}

export interface Policy {
  allow_self_approval: boolean;
  approval_timeout_s: number;
  material_banner: string;
}

export interface InputFile {
  path: string;
  name: string;
  size_kb: number;
  modified: number;
  origin: string;
}

export interface Finding {
  id: string;
  severity: string;
  sheet: string;
  message: string;
  where: string[];
  count: number;
}

export interface ValidateResult {
  path: string;
  horizon: string[];
  ok: boolean;
  counts: { ERROR: number; WARN: number; INFO: number };
  findings: Finding[];
}

export interface InspectResult {
  path: string;
  sha256: string;
  sheets: Record<string, { rows: number; cols: number }>;
  missing_sheets: string[];
  horizon?: string[];
  stray_header_cells_after_horizon?: { column: string; value: string }[];
  skus?: { total: number; by_country: Record<string, number>; by_category: Record<string, number> };
  demand?: {
    rows: number;
    rows_matched_to_sku_master: number;
    total_by_month_all_rows: Record<string, number>;
    total_horizon_all_rows: number;
    total_horizon_matched: number;
    note: string;
  };
  bom_lines?: number;
  components?: number;
  material_flags?: Record<string, number>;
  run_control?: { rows: number; unconfirmed: { parameter: string; value: unknown }[] };
  input_origin?: string | null;
  synthetic?: boolean;
  input_checks?: { total: number; by_priority: Record<string, number>; by_type_and_priority: Record<string, number> };
  plan_policy?: Record<string, unknown>;
  material_policy?: Record<string, unknown>;
}

export interface UploadResult {
  path: string;
  validation: ValidateResult;
}

export interface RunEntry {
  run: string;
  name: string;
  mode: string;
  kind: 'full' | 'preview';
  input: string | null;
  seconds: number | null;
  has_workbook: boolean;
}

export interface MonthFigures {
  demand: number | null;
  production: number | null;
  lost: number | null;
  lost_rm_pm: number | null;
  lost_capacity: number | null;
  lost_data_other: number | null;
  /** The Dashboard's own fill rate for the month (per cent), as read from the sheet. */
  fill_pct: number | null;
}

export interface RunSummary {
  source: string;
  plan_mode: PlanMode;
  horizon_text?: string | null;
  horizon: string[];
  by_month: Record<string, Partial<MonthFigures>>;
  demand_total: number | null;
  production_total: number | null;
  shortfall_total: number | null;
  fill_pct: number | null;
  lost_by_cause: Record<string, number | null> | null;
  additional_mp_peak: Record<string, number | null>;
  overtime_person_hours: number | null;
  skus_at_zero_days: Record<string, number | null>;
  checks: Record<string, string> | null;
  material: Record<string, number | null>;
  provenance?: Record<string, string>;
}

export interface RunSummaryResponse {
  kind: 'full' | 'preview';
  summary: RunSummary;
  note?: string;
}

/** Where the user is in the app, sent with each assistant message (the API validates it again). */
export interface PageContext {
  path: string;
  params: Record<string, string>;
}

export interface SheetFilter {
  column: string;
  op?: string;
  value: unknown;
}

export interface SheetRequest {
  run: string;
  sheet: string;
  filters?: SheetFilter[];
  columns?: string[];
  limit?: number;
  row_from?: number;
  row_to?: number;
}

export type SheetRow = Record<string, unknown>;

export interface SheetTable {
  kind: 'table';
  sheet: string;
  banner?: string;
  columns: string[];
  matched: number;
  returned: number;
  truncated: boolean;
  rows: SheetRow[];
}

export interface SheetRaw {
  kind: 'raw';
  sheet: string;
  banner?: string;
  row_range: [number, number];
  rows: { row: number; cells: Record<string, unknown> }[];
}

export type SheetResult = SheetTable | SheetRaw;

export interface BeforeAfter {
  [label: string]: number | null | undefined;
}

export interface CompareResult {
  error?: string;
  plan_mode?: PlanMode;
  labels?: [string, string];
  sources?: string[];
  headline?: string;
  note?: string;
  fill_pct?: BeforeAfter & { delta_points?: number | null };
  demand_total?: BeforeAfter & { delta?: number | null };
  production_total?: BeforeAfter & { delta?: number | null };
  shortfall_total?: BeforeAfter & { delta?: number | null };
  overtime_person_hours?: BeforeAfter & { delta?: number | null };
  lost_by_cause?: Record<string, BeforeAfter & { delta?: number | null }>;
  additional_mp_peak?: Record<string, BeforeAfter & { delta?: number | null }>;
  months_compared?: string[];
  by_month?: Record<string, { lost: BeforeAfter & { delta?: number | null }; production: BeforeAfter & { delta?: number | null }; fill_pct?: BeforeAfter & { delta?: number | null } }>;
  skus_at_zero_days?: Record<string, BeforeAfter>;
  checks_changed?: Record<string, [string | null, string | null]>;
  sku_lost_units_top_changes?: Record<string, unknown>[];
  material_bottlenecks?: {
    new: Record<string, { description?: unknown; released_if_fixed_alone?: unknown }>;
    cleared: Record<string, { description?: unknown; released_if_fixed_alone?: unknown }>;
    still_limiting: Record<string, Record<string, unknown>>;
  };
}

export interface JobParams {
  input_path: string;
  name: string;
  mode: string;
  preview: boolean;
}

export interface Job {
  id: string;
  status: string;
  params: JobParams;
  requested_by: string;
  approved_by: string | null;
  created: string;
  started: string | null;
  finished: string | null;
  result: { name?: string; kind?: string; seconds?: number; mode?: string } | null;
  error: string | null;
  /** Plain-language stage of a running job, from the solver's own output. Null when queued or finished. */
  progress?: string | null;
}

export interface Approval {
  id: string;
  kind: string;
  args: Record<string, unknown>;
  description: string;
  source: string;
  requested_by: string;
  /** True when the request changes cells outside the planner's yellow cells: the approver must tick an acknowledgement. */
  needs_ack?: boolean;
  status: string;
  decided_by: string | null;
  reason: string | null;
  created: string;
  decided: string | null;
}

export type StartRunResponse =
  | { status: 'queued'; job: Job }
  | { status: 'awaiting_approval'; approval: Approval };

export interface ChangeBrief {
  id: string;
  status: string;
  requested_by: string;
  reason: string;
  input_path: string;
  n_changes: number;
  approved_by: string | null;
  output_path: string | null;
}

export interface DiffEntry {
  sheet: string;
  cell: string;
  row?: number;
  key: Record<string, unknown>;
  column: string;
  old: unknown;
  new: unknown;
  reason: string;
  source: string;
  what_if?: string;
  /** true: a yellow (planner-owned) cell; false: outside the planner's yellow cells; null or missing: the workbook has no yellow marking. */
  yellow?: boolean | null;
}

export interface ChangeDetail extends Omit<ChangeBrief, 'n_changes'> {
  created: string;
  /** Number of changed cells outside the planner's yellow cells. */
  non_yellow?: number;
  /** What the requester took the change to mean, in plain words. */
  assumptions?: string[];
  applied?: string | null;
  diff: DiffEntry[];
  errors: (string | { message?: string })[];
}

/** GET /changes/{id}/result: a change set joined to the runs made on its original input and on its new version. */
export interface WhatIfPair {
  mode: string;
  before_run: string;
  after_run: string;
  before_kind: 'full' | 'preview';
  after_kind: 'full' | 'preview';
  compare: CompareResult;
  /** Full runs only: the materials that limit the new plan most, from the solver's Material_Bottlenecks sheet. */
  after_bottlenecks?: { code: string; description?: unknown; released_if_fixed_alone?: unknown }[];
}

export interface WhatIfResult {
  state: 'not_applied' | 'no_runs' | 'one_side' | 'ready';
  change: ChangeDetail;
  pairs: WhatIfPair[];
  /** Plan modes that have a run on one input but not the other, and which run is missing. */
  missing: { mode: string; needs: 'new version' | 'original input' }[];
}

export interface AuditEvent {
  ts: string;
  event: string;
  actor?: string;
  prev?: string;
  hash?: string;
  [field: string]: unknown;
}

export interface AuditVerify {
  ok: boolean;
  message: string;
}

export interface AssistantSession {
  id: string;
  role: string;
  input_path: string;
}
