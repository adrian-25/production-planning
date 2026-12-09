import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { POLICY, ME_APPROVER, ME_PLANNER, ME_VIEWER } from '../test/fixtures';
import { renderWithProviders } from '../test/render';
import { ApprovalCard, OWN_REQUEST_TEXT } from './ApprovalCard';

const DESCRIPTION = 'Run the solver\nInput: SYNTHETIC_Dec26_input.xlsx';
const card = (requestedBy: string, extra: Partial<Parameters<typeof ApprovalCard>[0]> = {}) => (
  <ApprovalCard id="ap-1" kind="run_solver" description={DESCRIPTION} requestedBy={requestedBy} source="ui" createdAt="2026-12-03T21:47:41" {...extra} />
);

describe('ApprovalCard: approver deciding someone else\'s request', () => {
  it('shows the full description, who asked, and enabled Approve and Decline', async () => {
    renderWithProviders(card('planner1'), ME_APPROVER);
    const approve = await screen.findByTestId('approval-approve');
    expect(approve).toBeEnabled();
    expect(screen.getByTestId('approval-decline')).toBeEnabled();
    expect(screen.getByLabelText('Full description of the request')).toHaveTextContent('Input: SYNTHETIC_Dec26_input.xlsx');
    expect(screen.getByText('planner1')).toBeInTheDocument();
    expect(screen.getByText(/Planner request/)).toBeInTheDocument();
    expect(screen.getByText('Waiting for an approver')).toBeInTheDocument();
    expect(screen.queryByText(OWN_REQUEST_TEXT)).not.toBeInTheDocument();
  });

  it('asks for confirmation, then approves through the API', async () => {
    const { api, user } = renderWithProviders(card('planner1'), ME_APPROVER, { 'POST /approvals/ap-1/decide': { json: { id: 'ap-1', status: 'approved' } } });
    await user.click(await screen.findByTestId('approval-approve'));
    const dialog = screen.getByRole('dialog', { name: 'Approve this request' });
    expect(api.callsTo('POST /approvals/ap-1/decide')).toHaveLength(0);
    await user.click(within(dialog).getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(screen.getByText(/Approved by approver1/)).toBeInTheDocument());
    expect(api.callsTo('POST /approvals/ap-1/decide')[0]?.body).toEqual({ approve: true, reason: null, acknowledge_non_yellow: false });
    expect(screen.queryByTestId('approval-approve')).not.toBeInTheDocument();
  });

  it('declines with an optional reason', async () => {
    const { api, user } = renderWithProviders(card('planner1'), ME_APPROVER, { 'POST /approvals/ap-1/decide': { json: { id: 'ap-1', status: 'declined' } } });
    await user.click(await screen.findByTestId('approval-decline'));
    await user.type(screen.getByLabelText('Reason (optional)'), 'wrong input');
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(screen.getByText(/Declined by approver1/)).toBeInTheDocument());
    expect(api.callsTo('POST /approvals/ap-1/decide')[0]?.body).toEqual({ approve: false, reason: 'wrong input', acknowledge_non_yellow: false });
  });

  it('cancelling the dialog changes nothing', async () => {
    const { api, user } = renderWithProviders(card('planner1'), ME_APPROVER);
    await user.click(await screen.findByTestId('approval-approve'));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(api.callsTo('POST /approvals/ap-1/decide')).toHaveLength(0);
  });

  it('shows the API refusal (403) as a message and keeps the buttons', async () => {
    const { user } = renderWithProviders(card('planner1'), ME_APPROVER, {
      'POST /approvals/ap-1/decide': { status: 403, json: { detail: 'you cannot approve your own request; another approver must decide' } },
    });
    await user.click(await screen.findByTestId('approval-approve'));
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    const messages = await screen.findAllByText('you cannot approve your own request; another approver must decide');
    expect(messages.length).toBeGreaterThan(0);
    expect(screen.getByTestId('approval-approve')).toBeInTheDocument();
  });
});

describe('ApprovalCard: the requester', () => {
  it('an approver sees "Needs a different approver" and cannot approve their own request', async () => {
    renderWithProviders(card('approver1'), ME_APPROVER);
    expect(await screen.findByText(OWN_REQUEST_TEXT)).toBeInTheDocument();
    const approve = screen.getByRole('button', { name: 'Approve' });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(OWN_REQUEST_TEXT);
    expect(screen.getByTestId('approval-decline')).toBeEnabled();
  });

  it('is case-insensitive about who the requester is', async () => {
    renderWithProviders(card('APPROVER1'), ME_APPROVER);
    expect(await screen.findByText(OWN_REQUEST_TEXT)).toBeInTheDocument();
  });

  it('allows self-approval only when the policy says so', async () => {
    renderWithProviders(card('approver1'), ME_APPROVER, { 'GET /policy': { json: { ...POLICY, allow_self_approval: true } } });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled());
  });

  it('a planner sees that only an approver can decide, and no buttons', async () => {
    renderWithProviders(card('planner1'), ME_PLANNER);
    const note = await screen.findByTestId('approval-no-role');
    expect(note).toHaveTextContent(`${OWN_REQUEST_TEXT}. Only an approver can decide this request.`);
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Decline' })).not.toBeInTheDocument();
  });

  it('a viewer who is not the requester just sees the waiting note', async () => {
    renderWithProviders(card('planner1'), ME_VIEWER);
    const note = await screen.findByTestId('approval-no-role');
    expect(note).toHaveTextContent('Only an approver can decide this request.');
    expect(note).not.toHaveTextContent(OWN_REQUEST_TEXT);
  });

  it('an unknown kind of request offers no buttons', async () => {
    renderWithProviders(card('planner1', { kind: 'something_new' }), ME_APPROVER);
    expect(await screen.findByTestId('approval-no-role')).toBeInTheDocument();
    expect(screen.getByText('Something new')).toBeInTheDocument();
  });
});

describe('ApprovalCard: finished requests', () => {
  it.each([
    ['approved', 'carol', /Approved by carol/],
    ['declined', 'dave', /Declined by dave/],
    ['expired', null, /Expired/],
  ])('shows %s requests without buttons', async (status, decidedBy, text) => {
    renderWithProviders(card('planner1', { status, decidedBy, reason: 'because' }), ME_APPROVER);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByTestId('approval-approve')).not.toBeInTheDocument();
    expect(screen.getByText('Reason given: because')).toBeInTheDocument();
  });

  it('shows approved without a name when none is known', async () => {
    renderWithProviders(card('planner1', { status: 'approved' }), ME_APPROVER);
    expect(await screen.findByText('Approved')).toBeInTheDocument();
  });
});

describe('ApprovalCard: cells outside the planner\'s yellow cells', () => {
  it('cannot be approved until the acknowledgement is ticked, and the tick is sent to the API', async () => {
    const { api, user } = renderWithProviders(card('planner1', { needsAck: true, kind: 'apply_changes' }), ME_APPROVER, { 'POST /approvals/ap-1/decide': { json: { id: 'ap-1', status: 'approved' } } });
    await user.click(await screen.findByTestId('approval-approve'));
    const dialog = screen.getByRole('dialog', { name: 'Approve this request' });
    expect(within(dialog).getByTestId('confirm-dialog-confirm')).toBeDisabled();
    await user.click(within(dialog).getByLabelText(/outside the planner's yellow cells/));
    expect(within(dialog).getByTestId('confirm-dialog-confirm')).toBeEnabled();
    await user.click(within(dialog).getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo('POST /approvals/ap-1/decide')).toHaveLength(1));
    expect(api.callsTo('POST /approvals/ap-1/decide')[0]?.body).toEqual({ approve: true, reason: null, acknowledge_non_yellow: true });
  });

  it('shows no acknowledgement when everything is a yellow cell', async () => {
    const { user } = renderWithProviders(card('planner1'), ME_APPROVER);
    await user.click(await screen.findByTestId('approval-approve'));
    expect(screen.queryByTestId('approval-ack')).not.toBeInTheDocument();
    expect(screen.getByTestId('confirm-dialog-confirm')).toBeEnabled();
  });
});
