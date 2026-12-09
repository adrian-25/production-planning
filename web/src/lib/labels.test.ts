import { describe, expect, it } from 'vitest';
import {
  approvalKindLabel, auditEventLabel, causeLabel, checkLabel, checkTone, humanize, isMaterialSheet, isSyntheticName, jobStatusLabel, jobStatusTone, modeLabel, originLabel,
  priorityLabel, roleLabel, severityLabel, severityTone, sourceLabel, statusLabel, statusTone,
} from './labels';

describe('labels never show raw enum values', () => {
  it('labels statuses', () => {
    expect(statusLabel('awaiting_approval')).toBe('Waiting for approval');
    expect(statusLabel('pending')).toBe('Waiting for approval');
    expect(statusLabel('applied')).toBe('Applied');
    expect(statusLabel('some_new_state')).toBe('Some new state');
    expect(statusLabel(null)).toBe('—');
    expect(statusTone('applied')).toBe('success');
    expect(statusTone('rejected')).toBe('danger');
    expect(statusTone('pending')).toBe('warning');
    expect(statusTone('weird')).toBe('neutral');
  });
  it('labels jobs, checks, severities, modes, roles', () => {
    expect(jobStatusLabel('done')).toBe('Finished');
    expect(jobStatusTone('failed')).toBe('danger');
    expect(jobStatusTone('queued')).toBe('neutral');
    expect(checkLabel('NOT_TESTED_INPUT_MISSING')).toBe('Not tested (input missing)');
    expect(checkTone('REVIEW')).toBe('warning');
    expect(severityLabel('WARN')).toBe('Warning');
    expect(severityTone('ERROR')).toBe('danger');
    expect(severityTone('INFO')).toBe('neutral');
    expect(modeLabel('CONSTRAINED')).toBe('Constrained');
    expect(modeLabel('both')).toContain('Both');
    expect(roleLabel('approver')).toBe('Approver');
  });
  it('labels sources, origins, kinds, causes, priorities and audit events', () => {
    expect(sourceLabel('user_stated')).toBe('Stated by the user');
    expect(originLabel('versioned')).toBe('New version after a change');
    expect(approvalKindLabel('run_solver')).toBe('Start a solver run');
    expect(causeLabel('lost_rm_pm')).toBe('Lost: RM/PM shortage');
    expect(priorityLabel('P1')).toBe('P1 (must fix)');
    expect(auditEventLabel('approval_decision')).toBe('Approval decided');
    expect(auditEventLabel('something_else')).toBe('Something else');
  });
  it('humanizes odd input', () => {
    expect(humanize('a_b-c')).toBe('A b c');
    expect(humanize('')).toBe('');
  });
  it('detects synthetic names and material sheets', () => {
    expect(isSyntheticName('SYNTHETIC_Dec26_input.xlsx')).toBe(true);
    expect(isSyntheticName('synthetic_x')).toBe(true);
    expect(isSyntheticName('Nov26.xlsx')).toBe(false);
    expect(isMaterialSheet('Material_Bottlenecks')).toBe(true);
    expect(isMaterialSheet('Component_Traceability')).toBe(true);
    expect(isMaterialSheet('Dashboard')).toBe(false);
  });
});
