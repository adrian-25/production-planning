import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CHANGE_DETAIL, CHANGES, ME_APPROVER, ME_PLANNER, ME_VIEWER, POLICY } from '../test/fixtures';
import { renderApp } from '../test/render';
import { DiffTable } from '../components/DiffTable';
import { render } from '@testing-library/react';

const ID = '20261203-214741-a98b5a';
const LIST = { 'GET /changes': { json: CHANGES } };
const detail = (extra = {}) => ({ [`GET /changes/${ID}`]: { json: { ...CHANGE_DETAIL, ...extra } } });
const PATH = `/changes?change=${ID}`;

describe('DiffTable', () => {
  it('shows sheet, cell, column, key, old -> new, source and reason exactly', () => {
    render(<DiffTable diff={CHANGE_DETAIL.diff} />);
    const table = screen.getByRole('table', { name: 'Exact changes (old value to new value)' });
    const first = within(table).getAllByRole('row')[1]!;
    const cells = within(first).getAllByRole('cell').map((c) => c.textContent);
    expect(cells).toEqual(['Material_Master', 'G10', 'Receipts_Nov', 'Component = 10010186', '22881.02', '→', '0', 'Stated by the user', 'Not marked', 'Delayed to March']);
    const second = within(within(table).getAllByRole('row')[2]!).getAllByRole('cell').map((c) => c.textContent);
    expect(second[4]).toBe('(empty)');
    expect(second[6]).toBe('22881.02');
    expect(second[7]).toBe('Planner decision');
    expect(within(first).getByLabelText('changes to')).toBeInTheDocument();
  });
  it('has an empty state', () => {
    render(<DiffTable diff={[]} />);
    expect(screen.getByText('This change set has no changes.')).toBeInTheDocument();
  });
});

describe('Changes screen: list and detail', () => {
  it('lists change sets with readable statuses, not raw values', async () => {
    renderApp('/changes', ME_VIEWER, LIST);
    const table = await screen.findByRole('table', { name: 'Change sets' });
    expect(within(table).getByText('Waiting for approval')).toBeInTheDocument();
    expect(within(table).getByText('Applied')).toBeInTheDocument();
    expect(within(table).queryByText('pending')).not.toBeInTheDocument();
    expect(within(table).getByText('Supplier delay')).toBeInTheDocument();
    expect(within(table).getAllByText('Nov26.xlsx')).toHaveLength(2);
    expect(screen.getByText('Choose a change set above to see its diff.')).toBeInTheDocument();
  });

  it('opens the diff of a change set from the list', async () => {
    const { user } = renderApp('/changes', ME_VIEWER, { ...LIST, ...detail() });
    await user.click(await screen.findByRole('button', { name: /Show the diff of change set 20261203-214/ }));
    expect(await screen.findByRole('table', { name: 'Exact changes (old value to new value)' })).toBeInTheDocument();
    expect(screen.getAllByText('Component = 10010186')).toHaveLength(2);
    expect(screen.getByText(/Proposed by planner1/)).toBeInTheDocument();
  });

  it('shows an empty list message', async () => {
    renderApp('/changes', ME_VIEWER, { 'GET /changes': { json: [] } });
    expect(await screen.findByText(/No change sets yet/)).toBeInTheDocument();
  });

  it('shows errors the API reports for a change set and the applied details', async () => {
    renderApp(PATH, ME_VIEWER, {
      ...LIST,
      ...detail({ status: 'applied', approved_by: 'approver1', applied: '2026-12-03T21:47:48', output_path: 'C:\\x\\Nov26_v1.xlsx', errors: ['first problem', { message: 'second problem' }, {}] }),
    });
    expect(await screen.findByText('first problem')).toBeInTheDocument();
    expect(screen.getByText('second problem')).toBeInTheDocument();
    expect(screen.getByText('Unknown problem')).toBeInTheDocument();
    expect(screen.getByText(/new version: Nov26_v1.xlsx/)).toBeInTheDocument();
    expect(screen.getByText(/decided by approver1; applied/)).toBeInTheDocument();
    expect(screen.queryByTestId('change-apply')).not.toBeInTheDocument();
  });

  it('shows the API error when the change set is unknown', async () => {
    renderApp(PATH, ME_VIEWER, { ...LIST, [`GET /changes/${ID}`]: { status: 404, json: { detail: 'unknown change set' } } });
    expect((await screen.findAllByText('unknown change set')).length).toBeGreaterThan(0);
  });
});

describe('Changes screen: who may apply or reject', () => {
  it('a planner cannot apply or reject and is told why', async () => {
    renderApp(PATH, ME_PLANNER, { ...LIST, ...detail() });
    const apply = await screen.findByTestId('change-apply');
    expect(apply).toBeDisabled();
    expect(apply).toHaveAccessibleDescription('Only an approver can apply or reject changes (your role: Planner).');
    expect(screen.getByTestId('change-reject')).toBeDisabled();
  });

  it('a viewer cannot apply or reject either', async () => {
    renderApp(PATH, ME_VIEWER, { ...LIST, ...detail() });
    expect(await screen.findByTestId('change-apply')).toHaveAccessibleDescription(/your role: Viewer/);
  });

  it('an approver cannot apply their own proposal (needs a different approver) but can still reject it', async () => {
    renderApp(PATH, ME_APPROVER, { ...LIST, ...detail({ requested_by: 'approver1' }) });
    const apply = await screen.findByTestId('change-apply');
    await waitFor(() => expect(apply).toHaveAccessibleDescription('You proposed this change: it needs a different approver.'));
    expect(apply).toBeDisabled();
    expect(screen.getByTestId('change-reject')).toBeEnabled();
  });

  it('an approver can apply someone else\'s change after confirming', async () => {
    const { api, user } = renderApp(PATH, ME_APPROVER, { ...LIST, ...detail(), [`POST /changes/${ID}/apply`]: { json: { ...CHANGE_DETAIL, status: 'applied' } } });
    const apply = await screen.findByTestId('change-apply');
    await waitFor(() => expect(apply).toBeEnabled());
    await user.click(apply);
    const dialog = screen.getByRole('dialog', { name: 'Apply this change' });
    expect(dialog).toHaveTextContent('You are approving and applying 2 cell changes to Nov26.xlsx');
    expect(api.callsTo(`POST /changes/${ID}/apply`)).toHaveLength(0);
    api.set(`GET /changes/${ID}`, { json: { ...CHANGE_DETAIL, status: 'applied', approved_by: 'approver1' } });
    await user.click(within(dialog).getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo(`POST /changes/${ID}/apply`)).toHaveLength(1));
    expect(api.callsTo(`POST /changes/${ID}/apply`)[0]?.headers.get('x-requested-with')).toBe('moz-web');
    expect(await screen.findByText(/Change applied/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId('change-apply')).not.toBeInTheDocument());
  });

  it('shows the API refusal when the API says no (409)', async () => {
    const { user } = renderApp(PATH, ME_APPROVER, {
      ...LIST,
      ...detail(),
      [`POST /changes/${ID}/apply`]: { status: 409, json: { detail: 'the input file changed since the proposal: propose again' } },
    });
    const apply = await screen.findByTestId('change-apply');
    await waitFor(() => expect(apply).toBeEnabled());
    await user.click(apply);
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    expect(await screen.findByTestId('change-problem')).toHaveTextContent('the input file changed since the proposal: propose again');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByTestId('change-apply')).toBeInTheDocument();
  });

  it('shows the API refusal for a self-approval even when the screen thought it was allowed (403)', async () => {
    const { user } = renderApp(PATH, ME_APPROVER, {
      ...LIST,
      ...detail({ requested_by: 'approver1' }),
      'GET /policy': { json: { ...POLICY, allow_self_approval: true } },
      [`POST /changes/${ID}/apply`]: { status: 403, json: { detail: 'a change set cannot be approved by the person who requested it; another approver must apply it' } },
    });
    const apply = await screen.findByTestId('change-apply');
    await waitFor(() => expect(apply).toBeEnabled());
    await user.click(apply);
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    expect(await screen.findByTestId('change-problem')).toHaveTextContent('another approver must apply it');
  });

  it('rejecting needs a reason of at least 3 characters and then calls the API', async () => {
    const { api, user } = renderApp(PATH, ME_APPROVER, { ...LIST, ...detail(), [`POST /changes/${ID}/reject`]: { json: { ...CHANGE_DETAIL, status: 'rejected' } } });
    const reject = await screen.findByTestId('change-reject');
    await waitFor(() => expect(reject).toBeEnabled());
    await user.click(reject);
    const dialog = screen.getByRole('dialog', { name: 'Reject this change' });
    const confirm = within(dialog).getByTestId('confirm-dialog-confirm');
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Why are you rejecting it/), 'no');
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Why are you rejecting it/), ' longer needed');
    await user.click(confirm);
    await waitFor(() => expect(api.callsTo(`POST /changes/${ID}/reject`)).toHaveLength(1));
    expect(api.callsTo(`POST /changes/${ID}/reject`)[0]?.body).toEqual({ why: 'no longer needed' });
    expect(await screen.findByText('Change rejected.')).toBeInTheDocument();
  });
});

describe('Changes screen: cells outside the planner\'s yellow cells', () => {
  const NON_YELLOW = { non_yellow: 1, requested_by: 'someone_else', diff: CHANGE_DETAIL.diff.map((d, i) => ({ ...d, yellow: i === 0 ? false : true })) };

  it('warns, labels each cell, and needs a tick before Apply goes through', async () => {
    const { api, user } = renderApp(PATH, ME_APPROVER, { ...LIST, ...detail(NON_YELLOW), [`POST /changes/${ID}/apply`]: { json: { ...CHANGE_DETAIL, status: 'applied' } } });
    expect(await screen.findByTestId('change-non-yellow')).toHaveTextContent('1 of 2 cell(s) are outside the planner');
    const table = screen.getByRole('table', { name: 'Exact changes (old value to new value)' });
    expect(within(table).getByText('NOT yellow')).toBeInTheDocument();
    expect(within(table).getByText('Yellow')).toBeInTheDocument();
    await user.click(await screen.findByTestId('change-apply'));
    expect(screen.getByTestId('confirm-dialog-confirm')).toBeDisabled();
    await user.click(screen.getByTestId('change-ack'));
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo(`POST /changes/${ID}/apply`)).toHaveLength(1));
    expect(api.callsTo(`POST /changes/${ID}/apply`)[0]?.body).toEqual({ acknowledge_non_yellow: true });
  });
});
