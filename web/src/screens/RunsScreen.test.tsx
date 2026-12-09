import { act, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { APPROVAL_OTHER, JOB_DONE, JOB_FAILED, JOB_QUEUED, ME_APPROVER, ME_PLANNER, ME_VIEWER, RUNS } from '../test/fixtures';
import { renderApp } from '../test/render';

const LISTS = { 'GET /runs': { json: RUNS }, 'GET /jobs': { json: [] } };
const SYN = 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx';

async function fillForm(user: ReturnType<typeof renderApp>['user'], name = '') {
  const select = await screen.findByLabelText('Input');
  await waitFor(() => expect(within(select).getAllByRole('option').length).toBeGreaterThan(1));
  await user.selectOptions(select, SYN);
  if (name) await user.type(screen.getByLabelText('Run name (optional)'), name);
}

describe('Runs screen: list', () => {
  it('groups runs by name, labels previews and links each mode', async () => {
    renderApp('/runs', ME_VIEWER, LISTS);
    const table = await screen.findByRole('table', { name: 'Runs' });
    expect(within(table).getByText('nov_reference')).toBeInTheDocument();
    expect(within(table).getByText('Preview (summary only, no workbook, no cause buckets)')).toBeInTheDocument();
    expect(within(table).getByText('Full run (workbook)')).toBeInTheDocument();
    expect(within(table).getByText('SYNTHETIC test data')).toBeInTheDocument();
    expect(within(table).getByText('13 s')).toBeInTheDocument();
    const links = within(table).getAllByRole('link', { name: 'Constrained' });
    expect(links[0]).toHaveAttribute('href', '/run?run=nov_reference%2Fconstrained');
    expect(links[1]).toHaveAttribute('href', '/run?run=syn_prev%5Bpreview%5D%2Fconstrained');
    expect(screen.queryByText('syn_prev[preview]')).not.toBeInTheDocument();
  });

  it('puts the page name in the browser tab title', async () => {
    renderApp('/runs', ME_VIEWER, LISTS);
    await screen.findByRole('heading', { level: 1, name: 'Runs' });
    await waitFor(() => expect(document.title).toBe('Runs - Production Planning'));
  });

  it('shows empty states', async () => {
    renderApp('/runs', ME_VIEWER, { 'GET /runs': { json: [] }, 'GET /jobs': { json: [] } });
    expect(await screen.findByText('No runs yet.')).toBeInTheDocument();
    expect(await screen.findByText('No jobs yet.')).toBeInTheDocument();
  });
});

describe('Runs screen: starting a run, by role', () => {
  it('an approver gets "Start run" and must confirm "You are approving this run"', async () => {
    const { api, user } = renderApp('/runs', ME_APPROVER, { ...LISTS, 'POST /runs': { json: { status: 'queued', job: JOB_QUEUED } } });
    await fillForm(user, 'my_run');
    expect(screen.getByText(/your confirmation approves this run/i)).toBeInTheDocument();
    await user.click(screen.getByTestId('start-run-submit'));
    const dialog = screen.getByRole('dialog', { name: 'You are approving this run' });
    expect(within(dialog).getByText('Name: my_run')).toBeInTheDocument();
    expect(within(dialog).getByText('Input: SYNTHETIC_Dec26_input.xlsx')).toBeInTheDocument();
    expect(within(dialog).getByText(/Both \(Unconstrained and Constrained\)/)).toBeInTheDocument();
    expect(api.callsTo('POST /runs')).toHaveLength(0);
    await user.click(within(dialog).getByTestId('confirm-dialog-confirm'));
    await waitFor(() => expect(api.callsTo('POST /runs')).toHaveLength(1));
    expect(api.callsTo('POST /runs')[0]?.body).toEqual({ input_path: SYN, name: 'my_run', mode: 'both', preview: false });
    expect(await screen.findByText(/Run approved and queued/)).toBeInTheDocument();
    expect(screen.queryByTestId('run-waiting')).not.toBeInTheDocument();
    await waitFor(() => expect(api.callsTo('GET /jobs').length).toBeGreaterThanOrEqual(2));
  });

  it('cancelling the approver dialog starts nothing', async () => {
    const { api, user } = renderApp('/runs', ME_APPROVER, LISTS);
    await fillForm(user);
    await user.click(screen.getByTestId('start-run-submit'));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(api.callsTo('POST /runs')).toHaveLength(0);
  });

  it('a planner gets "Request run" with no approval dialog, then sees "Waiting for approval"', async () => {
    const { api, user } = renderApp('/runs', ME_PLANNER, {
      ...LISTS,
      'POST /runs': { json: { status: 'awaiting_approval', approval: APPROVAL_OTHER } },
    });
    await fillForm(user);
    expect(screen.getByText(/waits for an approver before it starts/i)).toBeInTheDocument();
    const submit = screen.getByTestId('start-run-submit');
    expect(submit).toHaveTextContent('Request run');
    await user.click(await screen.findByLabelText('Preview run (summary only, no workbook, no cause buckets)'));
    await user.selectOptions(screen.getByLabelText('Mode'), 'constrained');
    await user.click(submit);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    const waiting = await screen.findByTestId('run-waiting');
    expect(waiting).toHaveTextContent('Waiting for approval');
    expect(waiting).toHaveTextContent('Input: SYNTHETIC_Dec26_input.xlsx');
    expect(api.callsTo('POST /runs')[0]?.body).toEqual({ input_path: SYN, mode: 'constrained', preview: true });
    expect(screen.queryByText(/Run approved and queued/)).not.toBeInTheDocument();
  });

  it('a viewer sees the form disabled with the reason', async () => {
    renderApp('/runs', ME_VIEWER, LISTS);
    const submit = await screen.findByTestId('start-run-submit');
    expect(submit).toBeDisabled();
    expect(submit).toHaveAccessibleDescription('Your role (Viewer) cannot start or request runs.');
  });

  it('checks the run name before sending', async () => {
    const { api, user } = renderApp('/runs', ME_APPROVER, LISTS);
    await fillForm(user, 'bad name!');
    await user.click(screen.getByTestId('start-run-submit'));
    expect(await screen.findByText('Use letters, digits and _ . - only (up to 80 characters).')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(api.callsTo('POST /runs')).toHaveLength(0);
  });

  it('shows the API refusal (409 name already used) and closes the dialog', async () => {
    const { user } = renderApp('/runs', ME_APPROVER, { ...LISTS, 'POST /runs': { status: 409, json: { detail: "a run called 'my_run' already exists; pick another name" } } });
    await fillForm(user, 'my_run');
    await user.click(screen.getByTestId('start-run-submit'));
    await user.click(screen.getByTestId('confirm-dialog-confirm'));
    expect(await screen.findByText("a run called 'my_run' already exists; pick another name")).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('a planner request that the API answers with 403 shows the message', async () => {
    const { user } = renderApp('/runs', ME_PLANNER, { ...LISTS, 'POST /runs': { status: 403, json: { detail: 'Your role (planner) may not request a run' } } });
    await fillForm(user);
    await user.click(screen.getByTestId('start-run-submit'));
    expect(await screen.findByText('Your role (planner) may not request a run')).toBeInTheDocument();
  });
});

describe('Runs screen: jobs', () => {
  it('labels job states in words, shows errors and links finished runs', async () => {
    renderApp('/runs', ME_VIEWER, { ...LISTS, 'GET /jobs': { json: [JOB_QUEUED, JOB_DONE, JOB_FAILED] } });
    const table = await screen.findByRole('table', { name: 'Solver jobs' });
    expect(within(table).getByRole('cell', { name: 'Queued' })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: /Finished/ })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: /Failed/ })).toBeInTheDocument();
    expect(within(table).getByText('RunRefused: not enough memory')).toBeInTheDocument();
    expect(within(table).getByRole('link', { name: 'Open Constrained' })).toHaveAttribute('href', '/run?run=run_b%5Bpreview%5D%2Fconstrained');
    expect(within(table).getByText('1 min 15 s')).toBeInTheDocument();
    expect(within(table).getByTestId('job-progress')).toHaveTextContent('Waiting for the worker to pick it up');
    expect(within(table).queryByText('queued')).not.toBeInTheDocument();
    expect(within(table).getAllByText('Both (Unconstrained and Constrained)')).toHaveLength(2);
  });

  it('shows a failed job without an error text', async () => {
    renderApp('/runs', ME_VIEWER, { ...LISTS, 'GET /jobs': { json: [{ ...JOB_FAILED, error: null }] } });
    expect(await screen.findByText('The job failed.')).toBeInTheDocument();
  });

  it('polls every 3 seconds while a job is queued, then stops and refreshes the run list', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let jobCalls = 0;
      const { api } = renderApp('/runs', ME_VIEWER, {
        'GET /runs': { json: RUNS },
        'GET /jobs': () => {
          jobCalls += 1;
          return { json: jobCalls < 3 ? [JOB_QUEUED] : [{ ...JOB_QUEUED, status: 'done', result: { name: 'run_a', kind: 'full', seconds: 5, mode: 'both' } }] };
        },
      });
      await screen.findByRole('cell', { name: 'Queued' });
      expect(jobCalls).toBe(1);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3100);
      });
      expect(jobCalls).toBe(2);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3100);
      });
      expect(await screen.findByRole('cell', { name: /Finished/ })).toBeInTheDocument();
      expect(jobCalls).toBe(3);
      const runsCalls = api.callsTo('GET /runs').length;
      expect(runsCalls).toBeGreaterThanOrEqual(2);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(7000);
      });
      expect(jobCalls).toBe(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it('does not poll when nothing is queued or running', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { api } = renderApp('/runs', ME_VIEWER, { ...LISTS, 'GET /jobs': { json: [JOB_DONE] } });
      await screen.findByRole('cell', { name: /Finished/ });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(7000);
      });
      expect(api.callsTo('GET /jobs')).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
