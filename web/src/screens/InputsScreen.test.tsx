import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { INPUTS, INSPECT, ME_APPROVER, ME_PLANNER, ME_VIEWER, VALIDATE } from '../test/fixtures';
import { renderApp } from '../test/render';

const CHECKS = { 'GET /inputs/validate': { json: VALIDATE }, 'GET /inputs/inspect': { json: INSPECT } };
const SYN_PATH = '/inputs?input=fixtures%2Finputs%2FSYNTHETIC_Dec26_input.xlsx';

describe('Inputs screen: list', () => {
  it('lists inputs with readable origins and a SYNTHETIC badge', async () => {
    renderApp('/inputs', ME_VIEWER);
    const table = await screen.findByRole('table', { name: 'Input workbooks' });
    expect(within(table).getByText(/SYNTHETIC_Dec26_input.xlsx/)).toBeInTheDocument();
    expect(within(table).getAllByText('SYNTHETIC test data')).toHaveLength(1);
    expect(within(table).getByText('Sample file')).toBeInTheDocument();
    expect(within(table).getByText('New version after a change')).toBeInTheDocument();
    expect(screen.getByText('Choose an input above to see its check results.')).toBeInTheDocument();
    expect(screen.queryByText('fixture')).not.toBeInTheDocument();
  });

  it('shows an empty state and an API error without a blank screen', async () => {
    renderApp('/inputs', ME_VIEWER, { 'GET /inputs': { json: [] } });
    expect(await screen.findByText(/No input workbooks found yet/)).toBeInTheDocument();
  });

  it('shows the API error with a retry button', async () => {
    const { api, user } = renderApp('/inputs', ME_VIEWER, { 'GET /inputs': { status: 500, json: { detail: 'database is down' } } });
    expect((await screen.findAllByText('database is down')).length).toBeGreaterThan(0);
    api.set('GET /inputs', { json: INPUTS });
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('table', { name: 'Input workbooks' })).toBeInTheDocument();
  });
});

describe('Inputs screen: check results', () => {
  it('shows validation counts, findings, the SYNTHETIC marker and the other tabs', async () => {
    const { api, user } = renderApp('/inputs', ME_VIEWER, CHECKS);
    await user.click(await screen.findByRole('button', { name: 'Show check results for SYNTHETIC_Dec26_input.xlsx' }));
    const view = await screen.findByTestId('validation-view');
    expect(within(view).getByText('No errors: this input can be used')).toBeInTheDocument();
    expect(within(view).getByText('0 errors')).toBeInTheDocument();
    expect(within(view).getByText('1 warnings')).toBeInTheDocument();
    expect(within(view).getByText('Warning')).toBeInTheDocument();
    expect(within(view).getByText('Note')).toBeInTheDocument();
    expect(within(view).getByText('A1; A2; A3 (and 1 more)')).toBeInTheDocument();
    expect(await screen.findByTestId('synthetic-flag')).toHaveTextContent('not for a real planning decision');
    expect(api.callsTo('GET /inputs/validate')[0]?.search.get('path')).toBe('fixtures/inputs/SYNTHETIC_Dec26_input.xlsx');

    await user.click(screen.getByRole('tab', { name: 'Unconfirmed settings' }));
    expect(await screen.findByText(/2 of 46 Run_Control rows are not confirmed/)).toBeInTheDocument();
    expect(screen.getByText('Horizon_Months')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: 'Input checks' }));
    expect(await screen.findByText('490 Input_Checks rows in total.')).toBeInTheDocument();
    expect(screen.getAllByText('P1 (must fix)').length).toBeGreaterThan(0);
    expect(screen.getByText('Excluded demand')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: 'Contents' }));
    expect(await screen.findByText('29,829,622')).toBeInTheDocument();
    expect(screen.getByText('Safety_Stock_Days')).toBeInTheDocument();
    expect(screen.getByText(/The solver plans only rows/)).toBeInTheDocument();
  });

  it('opens straight from the address and shows errors as danger with the fix-first message', async () => {
    renderApp(SYN_PATH, ME_VIEWER, {
      'GET /inputs/validate': { json: { ...VALIDATE, ok: false, counts: { ERROR: 2, WARN: 0, INFO: 0 }, findings: [] } },
      'GET /inputs/inspect': { json: { ...INSPECT, synthetic: false, run_control: { rows: 3, unconfirmed: [] }, input_checks: undefined, demand: undefined, skus: undefined, material_flags: undefined, plan_policy: undefined, material_policy: undefined, horizon: undefined } },
    });
    expect(await screen.findByText('Has errors: fix before running')).toBeInTheDocument();
    expect(screen.getByText('No findings.')).toBeInTheDocument();
    expect(screen.queryByTestId('synthetic-flag')).not.toBeInTheDocument();
  });

  it('shows a clean unconfirmed message and empty checks and contents', async () => {
    const { user } = renderApp(SYN_PATH, ME_VIEWER, {
      'GET /inputs/validate': { json: VALIDATE },
      'GET /inputs/inspect': { json: { ...INSPECT, run_control: undefined, input_checks: undefined, demand: undefined, skus: undefined, material_flags: undefined, plan_policy: undefined, material_policy: undefined, horizon: undefined, input_origin: undefined } },
    });
    await user.click(await screen.findByRole('tab', { name: 'Unconfirmed settings' }));
    expect(await screen.findByText('Every Run_Control row is confirmed.')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Input checks' }));
    expect(await screen.findByText('— Input_Checks rows in total.')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Contents' }));
    expect(await screen.findByRole('table', { name: 'Input workbook at a glance' })).toBeInTheDocument();
  });

  it('shows the API error for a file it cannot read', async () => {
    renderApp(SYN_PATH, ME_VIEWER, { 'GET /inputs/validate': { status: 400, json: { detail: 'path outside the allowed folders' } }, 'GET /inputs/inspect': { status: 400, json: { detail: 'path outside the allowed folders' } } });
    expect((await screen.findAllByText('path outside the allowed folders')).length).toBeGreaterThan(0);
  });
});

describe('Inputs screen: upload', () => {
  const file = () => new File(['PK'], 'Dec27_input.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });

  it('lets a planner upload, then shows the validation result of the stored file', async () => {
    const { api, user } = renderApp('/inputs', ME_PLANNER, {
      ...CHECKS,
      'POST /inputs': { json: { path: 'runs/inputs/uploads/Dec27_input.xlsx', validation: VALIDATE } },
    });
    const submit = await screen.findByTestId('upload-submit');
    expect(submit).toBeDisabled();
    await user.upload(screen.getByLabelText('Input workbook (.xlsx)'), file());
    expect(submit).toBeEnabled();
    await user.click(submit);
    const result = await screen.findByTestId('upload-result');
    expect(result).toHaveTextContent('Stored as Dec27_input.xlsx');
    expect(within(result).getByText('No errors: this input can be used')).toBeInTheDocument();
    const post = api.callsTo('POST /inputs')[0]!;
    expect(post.headers.get('x-requested-with')).toBe('moz-web');
    expect((post.body as FormData).get('file')).toBeInstanceOf(File);
    await waitFor(() => expect(api.callsTo('GET /inputs').length).toBeGreaterThanOrEqual(2));
    await waitFor(() => expect(api.callsTo('GET /inputs/validate').map((c) => c.search.get('path'))).toContain('runs/inputs/uploads/Dec27_input.xlsx'));
    expect(screen.getByTestId('upload-submit')).toBeDisabled();
  });

  it('shows the refusal message when the API refuses the file', async () => {
    const { user } = renderApp('/inputs', ME_APPROVER, { 'POST /inputs': { status: 400, json: { detail: 'this is not a MOZ/RSA input workbook (expected sheets are missing)' } } });
    await user.upload(await screen.findByLabelText('Input workbook (.xlsx)'), file());
    await user.click(screen.getByTestId('upload-submit'));
    expect(await screen.findByTestId('upload-refusal')).toHaveTextContent('Upload refused: this is not a MOZ/RSA input workbook');
    expect(screen.queryByTestId('upload-result')).not.toBeInTheDocument();
  });

  it('falls back to a plain message if the API sends no data and no error text', async () => {
    const { user } = renderApp('/inputs', ME_PLANNER, { 'POST /inputs': { text: 'null' } });
    await user.upload(await screen.findByLabelText('Input workbook (.xlsx)'), file());
    await user.click(screen.getByTestId('upload-submit'));
    expect(await screen.findByTestId('upload-refusal')).toHaveTextContent('Upload refused: The upload failed.');
  });

  it('does not offer upload to a viewer and says why', async () => {
    renderApp('/inputs', ME_VIEWER);
    expect(await screen.findByTestId('upload-not-allowed')).toHaveTextContent('Your role (Viewer) cannot upload inputs');
    expect(screen.queryByTestId('upload-submit')).not.toBeInTheDocument();
  });
});
