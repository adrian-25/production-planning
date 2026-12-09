/*
 * Kind: test helper (data)
 * Purpose: canned API answers shaped like the real JSON (captured from the running API), plus the three user roles.
 * Used by: all tests.
 */
import type {
  Approval, ChangeBrief, ChangeDetail, CompareResult, InputFile, InspectResult, Job, Me, Policy, RunEntry, RunSummaryResponse, ValidateResult,
} from '../api/types';

export const BANNER = 'Material Feasibility: CHECKED AGAINST EXISTING STOCK + PLANNED RECEIPTS ONLY - NOT A RE-OPTIMIZED PROCUREMENT PLAN';

export const ME_APPROVER: Me = {
  username: 'approver1',
  display_name: 'Approver One',
  role: 'approver',
  permissions: ['upload_input', 'propose_changes', 'apply_changes', 'run_solver', 'read_audit'],
};
export const ME_PLANNER: Me = { username: 'planner1', display_name: 'Planner One', role: 'planner', permissions: ['upload_input', 'propose_changes', 'read_audit'] };
export const ME_VIEWER: Me = { username: 'viewer1', display_name: 'Viewer One', role: 'viewer', permissions: ['read_audit'] };

export const POLICY: Policy = { allow_self_approval: false, approval_timeout_s: 900, material_banner: BANNER };

export const INPUTS: InputFile[] = [
  { path: 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx', name: 'SYNTHETIC_Dec26_input.xlsx', size_kb: 314, modified: 1796291198.6, origin: 'fixture' },
  { path: 'runs/inputs/Nov26_v1.xlsx', name: 'Nov26_v1.xlsx', size_kb: 320, modified: 1796314666.1, origin: 'versioned' },
];

export const VALIDATE: ValidateResult = {
  path: 'C:\\x\\SYNTHETIC_Dec26_input.xlsx',
  horizon: ['Dec', 'Jan'],
  ok: true,
  counts: { ERROR: 0, WARN: 1, INFO: 4 },
  findings: [
    { id: 'V14', severity: 'WARN', sheet: 'Run_Control', message: 'Input_Origin = SYNTHETIC_FROM_NOV26: synthetic data.', where: [], count: 0 },
    { id: 'V04', severity: 'INFO', sheet: 'Demand_Forecast', message: 'Non-numeric item codes.', where: ['A1', 'A2', 'A3', 'A4'], count: 4 },
  ],
};

export const INSPECT: InspectResult = {
  path: 'C:\\x\\SYNTHETIC_Dec26_input.xlsx',
  sha256: 'abc',
  sheets: { Run_Control: { rows: 46, cols: 5 } },
  missing_sheets: [],
  horizon: ['Dec 2026', 'Jan 2027'],
  skus: { total: 404, by_country: { MOZ: 212, RSA: 192 }, by_category: { BRAIDS: 266 } },
  demand: { rows: 398, rows_matched_to_sku_master: 394, total_by_month_all_rows: {}, total_horizon_all_rows: 29886500.5, total_horizon_matched: 29829622.4, note: 'The solver plans only rows that match SKU_Master.' },
  bom_lines: 5644,
  components: 396,
  material_flags: { OK: 338, REVIEW: 57 },
  run_control: { rows: 46, unconfirmed: [{ parameter: 'Horizon_Months', value: 'Dec 2026 - Mar 2027 (4 months)' }, { parameter: 'Empty_Value', value: null }] },
  input_origin: 'SYNTHETIC_FROM_NOV26',
  synthetic: true,
  input_checks: { total: 490, by_priority: { P1: 35, P3: 421 }, by_type_and_priority: { 'EXCLUDED_DEMAND|P1': 26, 'PPP_GAP|P1': 1 } },
  plan_policy: { Safety_Stock_Days: 30 },
  material_policy: { Frozen_Month_Rule: 'OVERLAP' },
};

export const RUNS: RunEntry[] = [
  { run: 'nov_reference/unconstrained', name: 'nov_reference', mode: 'unconstrained', kind: 'full', input: null, seconds: null, has_workbook: true },
  { run: 'nov_reference/constrained', name: 'nov_reference', mode: 'constrained', kind: 'full', input: null, seconds: null, has_workbook: true },
  { run: 'syn_prev[preview]/constrained', name: 'syn_prev[preview]', mode: 'constrained', kind: 'preview', input: 'C:\\x\\fixtures\\inputs\\SYNTHETIC_Dec26_input.xlsx', seconds: 13, has_workbook: false },
  { run: 'syn_prev[preview]/unconstrained', name: 'syn_prev[preview]', mode: 'unconstrained', kind: 'preview', input: 'C:\\x\\fixtures\\inputs\\SYNTHETIC_Dec26_input.xlsx', seconds: 130, has_workbook: false },
];

const MONTHS = { 'Nov-26': { demand: 100, production: 90, lost: 10, lost_rm_pm: 4, lost_capacity: 1, lost_data_other: 5, fill_pct: 90 }, 'Dec-26': { demand: 200, production: 190, lost: 10, lost_rm_pm: 5, lost_capacity: 0, lost_data_other: 5, fill_pct: 95 } };

export const SUMMARY_FULL: RunSummaryResponse = {
  kind: 'full',
  summary: {
    source: 'output_workbook',
    plan_mode: 'CONSTRAINED',
    horizon_text: 'Nov 2026 - Dec 2026 (2 months)',
    horizon: ['Nov-26', 'Dec-26'],
    by_month: MONTHS,
    demand_total: 300,
    production_total: 280,
    shortfall_total: 20,
    fill_pct: 93.3333,
    lost_by_cause: { lost_rm_pm: 9, lost_capacity: 1, lost_data_other: 10 },
    additional_mp_peak: { BML: 82.2, Beira: 13.5 },
    overtime_person_hours: 23289,
    skus_at_zero_days: { 'Nov-26': 20, 'Dec-26': 42 },
    checks: { HOR01: 'PASS', BAND01: 'REVIEW', PPP01: 'FAIL' },
    material: {},
    provenance: { shortfall_total: "Executive_Summary 'Total shortfall'" },
  },
};

export const SUMMARY_PREVIEW: RunSummaryResponse = {
  kind: 'preview',
  note: 'Preview run: summary only, no workbook and no cause buckets. Confirm with a full run.',
  summary: {
    ...SUMMARY_FULL.summary,
    source: 'preview',
    by_month: { 'Nov-26': { demand: 100, production: 90, lost: 10, lost_rm_pm: null, lost_capacity: null, lost_data_other: null, fill_pct: 90 }, 'Dec-26': { demand: 200, production: 190, lost: 10, fill_pct: 95 } },
    lost_by_cause: null,
    checks: null,
    material: { components: 194, negative_anywhere: 35, negative_inside_lead_time: 0, enforced_components: 149, something_new: 1 },
    provenance: undefined,
  },
};

export const SHEET_TABLE = {
  path: 'x',
  sheet: 'Material_Bottlenecks',
  banner: BANNER,
  kind: 'table' as const,
  header_row: 5,
  columns: ['Series', 'RM/PM Code', 'Description', 'Lost: Hard Shortage'],
  matched: 30,
  returned: 30,
  truncated: false,
  rows: Array.from({ length: 30 }, (_, i) => ({ row: i + 6, Series: '1-series', 'RM/PM Code': 10010670 + i, Description: `PP BOBBIN ${i}`, 'Lost: Hard Shortage': 132256.5 + i })),
};

export const SHEET_RAW = {
  path: 'x',
  sheet: 'Dashboard',
  kind: 'raw' as const,
  row_range: [1, 50] as [number, number],
  rows: [
    { row: 1, cells: { B: 'Index', C: 'Dashboard' } },
    { row: 3, cells: { B: 'Planner Dashboard', M: 12345.5 } },
  ],
};

export const JOB_QUEUED: Job = {
  id: 'job-0001-aaaaaaaa',
  status: 'queued',
  params: { input_path: 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx', name: 'run_a', mode: 'both', preview: false },
  requested_by: 'planner1',
  approved_by: 'approver1',
  created: '2026-12-03T21:47:41',
  started: null,
  finished: null,
  result: null,
  error: null,
};
export const JOB_DONE: Job = { ...JOB_QUEUED, id: 'job-0002', status: 'done', params: { ...JOB_QUEUED.params, name: 'run_b', mode: 'constrained', preview: true }, result: { name: 'run_b', kind: 'preview', seconds: 75, mode: 'constrained' } };
export const JOB_FAILED: Job = { ...JOB_QUEUED, id: 'job-0003', status: 'failed', approved_by: null, error: 'RunRefused: not enough memory' };

export const APPROVAL_OTHER: Approval = {
  id: 'ap-1',
  kind: 'run_solver',
  args: {},
  description: 'Run the solver\nInput: SYNTHETIC_Dec26_input.xlsx\nMode: both',
  source: 'ui',
  requested_by: 'planner1',
  status: 'pending',
  decided_by: null,
  reason: null,
  created: '2026-12-03T21:47:41',
  decided: null,
};
export const APPROVAL_OWN: Approval = { ...APPROVAL_OTHER, id: 'ap-2', kind: 'apply_changes', source: 'assistant', requested_by: 'approver1', description: 'Apply change set X\nMaterial_Master G10: 22881.02 -> 0' };

export const CHANGES: ChangeBrief[] = [
  { id: '20261203-214741-a98b5a', status: 'pending', requested_by: 'planner1', reason: 'Supplier delay', input_path: 'C:\\x\\Nov26.xlsx', n_changes: 2, approved_by: null, output_path: null },
  { id: '20261203-100000-bbbbbb', status: 'applied', requested_by: 'approver1', reason: 'Own change', input_path: 'C:\\x\\Nov26.xlsx', n_changes: 1, approved_by: 'approver1', output_path: 'C:\\x\\Nov26_v1.xlsx' },
];

export const CHANGE_DETAIL: ChangeDetail = {
  id: '20261203-214741-a98b5a',
  status: 'pending',
  requested_by: 'planner1',
  reason: 'Supplier delay',
  input_path: 'C:\\x\\Nov26.xlsx',
  approved_by: null,
  output_path: null,
  created: '2026-12-03T21:47:41',
  errors: [],
  diff: [
    { sheet: 'Material_Master', cell: 'G10', row: 10, key: { Component: 10010186 }, column: 'Receipts_Nov', old: 22881.02, new: 0, reason: 'Delayed to March', source: 'user_stated', what_if: 'material' },
    { sheet: 'Material_Master', cell: 'K10', row: 10, key: { Component: 10010186 }, column: 'Receipts_Mar', old: null, new: 22881.02, reason: 'Arrives in March', source: 'planner_decision' },
  ],
};

export const COMPARE: CompareResult = {
  plan_mode: 'CONSTRAINED',
  labels: ['Base', 'Delay'],
  sources: ['output_workbook', 'output_workbook'],
  headline: 'Fill 95.90 % -> 95.57 % (-0.34 points); shortfall 1,667,981 -> 1,804,483 units (+136,502).',
  note: 'At least one side is a preview run.',
  fill_pct: { Base: 95.9, Delay: 95.57, delta_points: -0.33 },
  demand_total: { Base: 40722648, Delay: 40722648, delta: 0 },
  production_total: { Base: 38193362, Delay: 38056859, delta: -136503 },
  shortfall_total: { Base: 1667981, Delay: 1804483, delta: 136502 },
  overtime_person_hours: { Base: 23289, Delay: 23289, delta: 1.09e-11 },
  lost_by_cause: { lost_rm_pm: { Base: 1, Delay: 2, delta: 1 } },
  additional_mp_peak: { BML: { Base: 82.2, Delay: 66.9, delta: -15.3 } },
  months_compared: ['Nov-26'],
  by_month: { 'Nov-26': { lost: { Base: 10, Delay: 20, delta: 10 }, production: { Base: 90, Delay: 80, delta: -10 } } },
  skus_at_zero_days: { 'Nov-26': { Base: 20, Delay: 25 } },
  checks_changed: { PPP01: ['PASS', 'FAIL'] },
  sku_lost_units_top_changes: [{ country: 'RSA', sku: '10000123', Base: 5, Delay: 50, delta: 45 }],
  material_bottlenecks: {
    new: { '10010670': { description: 'PP BOBBIN', released_if_fixed_alone: 135501 } },
    cleared: { '10010432': { description: 'TIARA COL 60', released_if_fixed_alone: 55939 } },
    still_limiting: { '10010999': { description: 'LABEL', Base: 100, Delay: 200 } },
  },
};

export const AUDIT = [
  { ts: '2026-12-03T16:19:58+00:00', event: 'refuse', actor: 'planner1', tool: 'run_solver', why: 'role', prev: 'p1', hash: 'h1' },
  { ts: '2026-12-03T16:20:58+00:00', event: 'approval_decision', actor: 'approver1', request: 'ap-1', decision: 'approved', prev: 'h1', hash: 'h2' },
];
