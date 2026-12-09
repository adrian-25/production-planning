import { act, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { APPROVAL_OTHER, APPROVAL_OWN, AUDIT, ME_APPROVER, ME_PLANNER, ME_VIEWER } from '../test/fixtures';
import { renderApp } from '../test/render';

const PENDING = { 'GET /approvals': { json: [APPROVAL_OTHER, APPROVAL_OWN] } };

describe('Approvals screen', () => {
  it('lists pending requests with the full description and who asked', async () => {
    renderApp('/approvals', ME_APPROVER, PENDING);
    const cards = await screen.findAllByTestId('approval-card');
    expect(cards).toHaveLength(2);
    expect(within(cards[0]!).getByText('Start a solver run')).toBeInTheDocument();
    expect(within(cards[0]!).getByLabelText('Full description of the request')).toHaveTextContent('Mode: both');
    expect(within(cards[0]!).getByText('planner1')).toBeInTheDocument();
    expect(within(cards[0]!).getByText(/Planner request/)).toBeInTheDocument();
    expect(within(cards[1]!).getByText('Apply a change to an input')).toBeInTheDocument();
    expect(within(cards[1]!).getByText(/Assistant/)).toBeInTheDocument();
  });

  it('lets the approver approve someone else\'s request but not their own', async () => {
    const { api, user } = renderApp('/approvals', ME_APPROVER, { ...PENDING, 'POST /approvals/ap-1/decide': { json: { id: 'ap-1', status: 'approved' } } });
    const cards = await screen.findAllByTestId('approval-card');
    await waitFor(() => expect(within(cards[1]!).getByText('Needs a different approver')).toBeInTheDocument());
    expect(within(cards[1]!).getByRole('button', { name: 'Approve' })).toBeDisabled();
    const approve = within(cards[0]!).getByRole('button', { name: 'Approve' });
    expect(approve).toBeEnabled();
    await user.click(approve);
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo('POST /approvals/ap-1/decide')).toHaveLength(1));
    expect(api.callsTo('POST /approvals/ap-1/decide')[0]?.body).toEqual({ approve: true, reason: null, acknowledge_non_yellow: false });
    await waitFor(() => expect(api.callsTo('GET /approvals').length).toBeGreaterThanOrEqual(2));
  });

  it('shows a count badge in the navigation that matches the list', async () => {
    renderApp('/approvals', ME_APPROVER, PENDING);
    expect(await screen.findByTestId('approvals-count')).toHaveTextContent('2');
  });

  it('shows an empty state', async () => {
    renderApp('/approvals', ME_APPROVER);
    expect(await screen.findByTestId('no-approvals')).toHaveTextContent('Nothing is waiting for approval.');
    expect(screen.queryByTestId('approvals-count')).not.toBeInTheDocument();
  });

  it('a planner sees their own request waiting, with no approve button', async () => {
    renderApp('/approvals', ME_PLANNER, { 'GET /approvals': { json: [APPROVAL_OTHER] } });
    expect(await screen.findByTestId('approval-no-role')).toHaveTextContent('Needs a different approver. Only an approver can decide this request.');
  });

  it('refreshes the list every 3 seconds', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let calls = 0;
      renderApp('/approvals', ME_APPROVER, {
        'GET /approvals': () => {
          calls += 1;
          return { json: calls < 2 ? [] : [APPROVAL_OTHER] };
        },
      });
      await screen.findByTestId('no-approvals');
      expect(calls).toBe(1);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3100);
      });
      expect(await screen.findByTestId('approval-card')).toBeInTheDocument();
      expect(calls).toBe(2);
      expect(screen.getByTestId('approvals-count')).toHaveTextContent('1');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('Audit screen', () => {
  const routes = { 'GET /audit': { json: AUDIT } };

  it('shows events in readable form and asks for the latest 200', async () => {
    const { api } = renderApp('/audit', ME_VIEWER, routes);
    const table = await screen.findByRole('table', { name: 'Audit events' });
    expect(within(table).getByText('Refused')).toBeInTheDocument();
    expect(within(table).getByText('Approval decided')).toBeInTheDocument();
    expect(within(table).queryByText('approval_decision')).not.toBeInTheDocument();
    expect(within(table).getByText('approver1')).toBeInTheDocument();
    expect(within(table).getByText(/tool: run_solver; why: role/)).toBeInTheDocument();
    expect(api.callsTo('GET /audit')[0]?.search.get('last')).toBe('200');
    expect(screen.getByText('Showing 2 of the latest 2 events.')).toBeInTheDocument();
  });

  it('filters by event', async () => {
    const { user } = renderApp('/audit', ME_VIEWER, routes);
    await screen.findByRole('table', { name: 'Audit events' });
    await user.selectOptions(screen.getByLabelText('Filter by event'), 'refuse');
    const table = screen.getByRole('table', { name: 'Audit events' });
    expect(within(table).getByText('Refused')).toBeInTheDocument();
    expect(within(table).queryByText('Approval decided')).not.toBeInTheDocument();
    expect(screen.getByText('Showing 1 of the latest 2 events.')).toBeInTheDocument();
  });

  it('verifies the chain and shows an intact verdict', async () => {
    const { user } = renderApp('/audit', ME_VIEWER, { ...routes, 'GET /audit/verify': { json: { ok: true, message: '2 events, chain intact' } } });
    await user.click(await screen.findByTestId('audit-verify'));
    const verdict = await screen.findByTestId('audit-verdict');
    expect(verdict).toHaveTextContent('Chain intact');
    expect(verdict).toHaveTextContent('2 events, chain intact');
  });

  it('shows a broken chain as a failure with the API message', async () => {
    const { user } = renderApp('/audit', ME_VIEWER, { ...routes, 'GET /audit/verify': { json: { ok: false, message: 'hash mismatch at line 2' } } });
    await user.click(await screen.findByTestId('audit-verify'));
    expect(await screen.findByTestId('audit-verdict')).toHaveTextContent('Chain brokenhash mismatch at line 2'.replace('brokenhash', 'broken hash'));
  });

  it('shows the API message when the check fails', async () => {
    const { user } = renderApp('/audit', ME_VIEWER, { ...routes, 'GET /audit/verify': { status: 500, json: { detail: 'audit file unreadable' } } });
    await user.click(await screen.findByTestId('audit-verify'));
    expect(await screen.findByText('audit file unreadable')).toBeInTheDocument();
    expect(screen.queryByTestId('audit-verdict')).not.toBeInTheDocument();
  });

  it('tells a role without audit access why it cannot read it', async () => {
    const { api } = renderApp('/audit', { ...ME_VIEWER, permissions: [] }, routes);
    expect(await screen.findByTestId('audit-not-allowed')).toHaveTextContent('Your role (Viewer) may not read the audit log.');
    expect(api.callsTo('GET /audit')).toHaveLength(0);
  });

  it('shows events with no actor and a long details field shortened', async () => {
    renderApp('/audit', ME_VIEWER, { 'GET /audit': { json: [{ ts: '2026-12-03T16:19:58+00:00', event: 'weird_event', note: 'x'.repeat(400) }] } });
    const table = await screen.findByRole('table', { name: 'Audit events' });
    expect(within(table).getByText('Weird event')).toBeInTheDocument();
    expect(within(table).getByText(/^note: x+…$/)).toBeInTheDocument();
  });
});
