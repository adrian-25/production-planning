import { describe, expect, it } from 'vitest';
import { mockApi } from '../test/mockApi';
import { api } from './endpoints';

describe('endpoint functions build the right requests', () => {
  it('sends each call to the right method and path with the right body', async () => {
    const m = mockApi({});
    const file = new File(['x'], 'a.xlsx');
    await api.login('u', 'p');
    await api.me();
    await api.logout();
    await api.policy();
    await api.listInputs();
    await api.inspectInput('fixtures/inputs/a b.xlsx');
    await api.validateInput('fixtures/inputs/a.xlsx');
    await api.uploadInput(file);
    await api.listRuns();
    await api.runSummary('x[preview]/constrained');
    await api.runSheet({ run: 'r/constrained', sheet: 'Dashboard', limit: 5 });
    await api.startRun({ input_path: 'p', mode: 'both', preview: false });
    await api.listJobs();
    await api.compare('a/constrained', 'b/constrained', 'Base', '');
    await api.listChanges();
    await api.getChange('c1');
    await api.applyChange('c1');
    await api.rejectChange('c1', 'no good');
    await api.listApprovals();
    await api.decideApproval('a1', true);
    await api.decideApproval('a1', false, 'because');
    await api.listAudit();
    await api.verifyAudit();
    await api.createAssistantSession(null);
    await api.closeAssistantSession('s1');
    const seen = m.calls.map((c) => `${c.method} ${c.path}${c.search.toString() ? `?${c.search.toString()}` : ''}`);
    expect(seen).toEqual([
      'POST /auth/login',
      'GET /auth/me',
      'POST /auth/logout',
      'GET /policy',
      'GET /inputs',
      'GET /inputs/inspect?path=fixtures%2Finputs%2Fa+b.xlsx',
      'GET /inputs/validate?path=fixtures%2Finputs%2Fa.xlsx',
      'POST /inputs',
      'GET /runs',
      'GET /runs/summary?run=x%5Bpreview%5D%2Fconstrained',
      'POST /runs/sheet',
      'POST /runs',
      'GET /jobs',
      'POST /compare',
      'GET /changes',
      'GET /changes/c1',
      'POST /changes/c1/apply',
      'POST /changes/c1/reject',
      'GET /approvals?status=pending',
      'POST /approvals/a1/decide',
      'POST /approvals/a1/decide',
      'GET /audit?last=200',
      'GET /audit/verify',
      'POST /assistant/sessions',
      'DELETE /assistant/sessions/s1',
    ]);
    expect(m.calls[0]?.body).toEqual({ username: 'u', password: 'p' });
    expect(m.calls[13]?.body).toEqual({ before: 'a/constrained', after: 'b/constrained', label_before: 'Base' });
    expect(m.calls[17]?.body).toEqual({ why: 'no good' });
    expect(m.calls[19]?.body).toEqual({ approve: true, reason: null, acknowledge_non_yellow: false });
    expect(m.calls[20]?.body).toEqual({ approve: false, reason: 'because', acknowledge_non_yellow: false });
    expect((m.calls[7]?.body as FormData).get('file')).toBeInstanceOf(File);
  });

  it('builds the download link for a run (a normal link, so the cookie is sent)', () => {
    expect(api.downloadUrl('nov/constrained')).toBe('/api/runs/download?run=nov%2Fconstrained');
  });

  it('streams a message to the right path', async () => {
    const m = mockApi({ 'POST /assistant/sessions/s1/messages': { stream: ['event: end\ndata: {}\n\n'] } });
    const types: string[] = [];
    await api.sendAssistantMessage('s1', 'hello', { onEvent: (e) => types.push(e.type) });
    expect(types).toEqual(['end']);
    expect(m.calls[0]?.body).toEqual({ text: 'hello' });
  });
});
