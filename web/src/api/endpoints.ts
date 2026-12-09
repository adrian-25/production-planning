/*
 * Kind: API client (typed endpoint functions)
 * Purpose: one function per backend endpoint, so screens never build URLs or bodies by hand.
 * Used by: hooks and screens.
 */
import { apiUrl, request, streamPost, type ApiResult, type StreamOptions } from './client';
import type {
  Approval, AssistantSession, AuditEvent, AuditVerify, ChangeBrief, ChangeDetail, CompareResult, InputFile, InspectResult, Job, Me, Policy,
  PageContext, RunEntry, RunMode, RunSummaryResponse, SheetRequest, SheetResult, StartRunResponse, UploadResult, ValidateResult, WhatIfResult,
} from './types';

const q = encodeURIComponent;

export const api = {
  // auth
  login: (username: string, password: string): Promise<ApiResult<Me>> => request('POST', '/auth/login', { body: { username, password }, skipUnauthorized: true }),
  me: (): Promise<ApiResult<Me>> => request('GET', '/auth/me', { skipUnauthorized: true }),
  logout: (): Promise<ApiResult<{ ok: boolean }>> => request('POST', '/auth/logout', { skipUnauthorized: true }),
  policy: (): Promise<ApiResult<Policy>> => request('GET', '/policy'),

  // inputs
  listInputs: (): Promise<ApiResult<InputFile[]>> => request('GET', '/inputs'),
  inspectInput: (path: string): Promise<ApiResult<InspectResult>> => request('GET', `/inputs/inspect?path=${q(path)}`),
  validateInput: (path: string): Promise<ApiResult<ValidateResult>> => request('GET', `/inputs/validate?path=${q(path)}`),
  uploadInput: (file: File): Promise<ApiResult<UploadResult>> => {
    const form = new FormData();
    form.append('file', file);
    return request('POST', '/inputs', { form });
  },

  // runs and jobs
  listRuns: (): Promise<ApiResult<RunEntry[]>> => request('GET', '/runs'),
  runSummary: (run: string): Promise<ApiResult<RunSummaryResponse>> => request('GET', `/runs/summary?run=${q(run)}`),
  runSheet: (body: SheetRequest): Promise<ApiResult<SheetResult>> => request('POST', '/runs/sheet', { body }),
  downloadUrl: (run: string): string => apiUrl(`/runs/download?run=${q(run)}`),
  startRun: (body: { input_path: string; name?: string; mode: RunMode; preview: boolean }): Promise<ApiResult<StartRunResponse>> => request('POST', '/runs', { body }),
  listJobs: (): Promise<ApiResult<Job[]>> => request('GET', '/jobs'),
  compare: (before: string, after: string, labelBefore?: string, labelAfter?: string): Promise<ApiResult<CompareResult>> =>
    request('POST', '/compare', { body: { before, after, label_before: labelBefore || undefined, label_after: labelAfter || undefined } }),

  // change sets
  listChanges: (): Promise<ApiResult<ChangeBrief[]>> => request('GET', '/changes'),
  getChange: (id: string): Promise<ApiResult<ChangeDetail>> => request('GET', `/changes/${q(id)}`),
  getChangeResult: (id: string): Promise<ApiResult<WhatIfResult>> => request('GET', `/changes/${q(id)}/result`),
  applyChange: (id: string, acknowledgeNonYellow = false): Promise<ApiResult<ChangeDetail>> =>
    request('POST', `/changes/${q(id)}/apply`, { body: { acknowledge_non_yellow: acknowledgeNonYellow } }),
  rejectChange: (id: string, why: string): Promise<ApiResult<ChangeDetail>> => request('POST', `/changes/${q(id)}/reject`, { body: { why } }),

  // approvals
  listApprovals: (status = 'pending'): Promise<ApiResult<Approval[]>> => request('GET', `/approvals?status=${q(status)}`),
  decideApproval: (id: string, approve: boolean, reason?: string, acknowledgeNonYellow = false): Promise<ApiResult<Approval>> =>
    request('POST', `/approvals/${q(id)}/decide`, { body: { approve, reason: reason || null, acknowledge_non_yellow: acknowledgeNonYellow } }),

  // audit
  listAudit: (last = 200): Promise<ApiResult<AuditEvent[]>> => request('GET', `/audit?last=${last}`),
  verifyAudit: (): Promise<ApiResult<AuditVerify>> => request('GET', '/audit/verify'),

  // assistant
  createAssistantSession: (inputPath: string | null): Promise<ApiResult<AssistantSession>> =>
    request('POST', '/assistant/sessions', { body: { input_path: inputPath } }),
  sendAssistantMessage: (id: string, text: string, options: StreamOptions, page?: PageContext): Promise<ApiResult<null>> =>
    streamPost(`/assistant/sessions/${q(id)}/messages`, page ? { text, page } : { text }, options),
  artifactUrl: (name: string): string => apiUrl(`/artifacts/download?name=${q(name)}`),
  closeAssistantSession: (id: string): Promise<ApiResult<{ ok: boolean }>> => request('DELETE', `/assistant/sessions/${q(id)}`),
};
