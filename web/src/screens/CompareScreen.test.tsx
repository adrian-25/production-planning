import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BANNER, COMPARE, ME_VIEWER, RUNS } from '../test/fixtures';
import { renderApp } from '../test/render';

const base = { 'GET /runs': { json: RUNS } };

async function choose(user: ReturnType<typeof renderApp>['user'], before = 'nov_reference/constrained', after = 'syn_prev[preview]/constrained') {
  const select = await screen.findByLabelText('Before');
  await waitFor(() => expect(within(select).getAllByRole('option').length).toBeGreaterThan(1));
  await user.selectOptions(select, before);
  await user.selectOptions(screen.getByLabelText('After'), after);
}

describe('Compare screen', () => {
  it('only offers runs of the same plan mode as the before run', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, base);
    const before = await screen.findByLabelText('Before');
    await waitFor(() => expect(within(before).getAllByRole('option').length).toBe(5));
    expect(screen.getByRole('button', { name: 'Compare' })).toBeDisabled();
    await user.selectOptions(before, 'nov_reference/constrained');
    const after = screen.getByLabelText('After');
    const names = within(after).getAllByRole('option').map((o) => o.textContent);
    expect(names).toEqual(['Choose the after run', 'nov_reference, Constrained', 'syn_prev, Constrained (preview)']);
    expect(within(after).getByRole('option', { name: 'nov_reference, Constrained' })).toBeDisabled();
    expect(after).toHaveAccessibleDescription('Only runs with the same plan mode as the before run are offered.');
  });

  it('shows the headline, note and the before / after / change tables', async () => {
    const { api, user } = renderApp('/compare', ME_VIEWER, { ...base, 'POST /compare': { json: COMPARE } });
    await choose(user);
    await user.type(screen.getByLabelText('Label for before (optional)'), 'Base');
    await user.type(screen.getByLabelText('Label for after (optional)'), 'Delay');
    await user.click(screen.getByTestId('compare-submit'));
    expect(await screen.findByTestId('compare-headline')).toHaveTextContent('Fill 95.90 % -> 95.57 %');
    expect(screen.getByText('At least one side is a preview run.')).toBeInTheDocument();
    expect(api.callsTo('POST /compare')[0]?.body).toEqual({ before: 'nov_reference/constrained', after: 'syn_prev[preview]/constrained', label_before: 'Base', label_after: 'Delay' });

    const fill = screen.getByRole('table', { name: 'Fill rate' });
    expect(within(fill).getByRole('columnheader', { name: 'Base (%)' })).toBeInTheDocument();
    expect(within(fill).getByRole('row', { name: /Fill rate 95.90 % 95.57 % -0.33/ })).toBeInTheDocument();

    const totals = screen.getByRole('table', { name: 'Totals' });
    expect(within(totals).getByRole('row', { name: /Shortfall 1,667,981 1,804,483 \+136,502/ })).toBeInTheDocument();
    expect(within(totals).getByRole('row', { name: /Demand 40,722,648 40,722,648 0/ })).toBeInTheDocument();
    expect(within(totals).getByRole('row', { name: /Overtime \(person-hours\) 23,289 23,289 0$/ })).toBeInTheDocument();

    expect(within(screen.getByRole('table', { name: 'Lost units by cause' })).getByText('Lost: RM/PM shortage')).toBeInTheDocument();
    expect(within(screen.getByRole('table', { name: 'Additional manpower at the peak month' })).getByText('BML')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Lost units by month' })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Production by month' })).toBeInTheDocument();
    expect(within(screen.getByRole('table', { name: 'SKUs at zero days of cover' })).getByRole('row', { name: /Nov-26 20 25/ })).toBeInTheDocument();
    const checks = screen.getByRole('table', { name: 'Solver checks that changed' });
    expect(within(checks).getByText('Passed')).toBeInTheDocument();
    expect(within(checks).getByText('Failed')).toBeInTheDocument();
    const top = screen.getByRole('table', { name: 'SKUs with the biggest change in lost units' });
    expect(within(top).getByRole('row', { name: /RSA 10000123 5 50 \+45/ })).toBeInTheDocument();
    expect(within(top).getByRole('columnheader', { name: 'Change (units)' })).toBeInTheDocument();
  });

  it('shows the material banner above the material bottlenecks', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, { ...base, 'POST /compare': { json: COMPARE } });
    await choose(user);
    await user.click(screen.getByTestId('compare-submit'));
    const banner = await screen.findByTestId('material-banner');
    expect(banner.textContent).toBe(BANNER);
    const table = screen.getByRole('table', { name: 'Material bottlenecks that changed' });
    expect(banner.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(table).getByRole('row', { name: /10010670 New bottleneck PP BOBBIN 135,501/ })).toBeInTheDocument();
    expect(within(table).getByRole('row', { name: /10010432 Cleared TIARA COL 60 55,939/ })).toBeInTheDocument();
    expect(within(table).getByRole('row', { name: /10010999 Still limiting LABEL 100 to 200/ })).toBeInTheDocument();
  });

  it('shows the error text when the API compares two different modes', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, { ...base, 'POST /compare': { json: { error: 'plan modes differ (CONSTRAINED vs UNCONSTRAINED); compare Constrained with Constrained' } } });
    await choose(user);
    await user.click(screen.getByTestId('compare-submit'));
    expect(await screen.findByTestId('compare-error')).toHaveTextContent('plan modes differ');
    expect(screen.queryByTestId('compare-result')).not.toBeInTheDocument();
  });

  it('shows a refusal from the API as a message', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, { ...base, 'POST /compare': { status: 400, json: { detail: 'that run is a preview (no workbook)' } } });
    await choose(user);
    await user.click(screen.getByTestId('compare-submit'));
    expect((await screen.findAllByText('that run is a preview (no workbook)')).length).toBeGreaterThan(0);
  });

  it('clears the after run when the before run changes', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, base);
    await choose(user);
    await user.selectOptions(screen.getByLabelText('Before'), 'nov_reference/unconstrained');
    expect(screen.getByLabelText('After')).toHaveValue('');
    expect(screen.getByTestId('compare-submit')).toBeDisabled();
  });

  it('copes with a minimal response that has only the totals', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, {
      ...base,
      'POST /compare': { json: { plan_mode: 'CONSTRAINED', demand_total: { before: 1, after: 2, delta: 1 }, checks_changed: {}, sku_lost_units_top_changes: [] } },
    });
    await choose(user);
    await user.click(screen.getByTestId('compare-submit'));
    const totals = await screen.findByRole('table', { name: 'Totals' });
    expect(within(totals).getByRole('columnheader', { name: 'before (units)' })).toBeInTheDocument();
    expect(screen.queryByTestId('compare-headline')).not.toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Solver checks that changed' })).not.toBeInTheDocument();
  });

  it('copes with empty material bottlenecks and an empty list of months', async () => {
    const { user } = renderApp('/compare', ME_VIEWER, {
      ...base,
      'POST /compare': { json: { ...COMPARE, by_month: {}, material_bottlenecks: { new: {}, cleared: {}, still_limiting: {} }, sku_lost_units_top_changes: [{ sku: 'x', note: 'text', delta: 1 }] } },
    });
    await choose(user);
    await user.click(screen.getByTestId('compare-submit'));
    expect(await screen.findByText('No change in the material bottlenecks.')).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Lost units by month' })).not.toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Note' })).toBeInTheDocument();
  });
});
