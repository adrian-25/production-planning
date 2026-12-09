import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { BANNER, ME_VIEWER, RUNS, SHEET_RAW, SHEET_TABLE, SUMMARY_FULL, SUMMARY_PREVIEW } from '../test/fixtures';
import type { Handler } from '../test/mockApi';
import { renderApp } from '../test/render';

const FULL = '/run?run=nov_reference%2Fconstrained';
const PREVIEW = '/run?run=syn_prev%5Bpreview%5D%2Fconstrained';

const routes = (summary: unknown, sheet: Handler = { json: SHEET_RAW }): Record<string, Handler> => ({
  'GET /runs': { json: RUNS },
  'GET /runs/summary': { json: summary },
  'POST /runs/sheet': sheet,
});

describe('Run detail: full run', () => {
  it('shows the KPIs and the labelled tables with units', async () => {
    renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL));
    expect(await screen.findByRole('heading', { level: 1, name: 'Plan' })).toBeInTheDocument();
    expect(screen.getByText(/nov_reference, Constrained/)).toBeInTheDocument();
    const kpis = await screen.findByRole('list', { name: 'Key figures' });
    expect(within(kpis).getByText('93.33 %')).toBeInTheDocument();
    expect(within(kpis).getAllByText('units')).toHaveLength(4);

    const headline = screen.getByRole('table', { name: 'Headline figures' });
    expect(within(headline).getByText('Constrained')).toBeInTheDocument();
    expect(within(headline).getByText('Nov 2026 - Dec 2026 (2 months)')).toBeInTheDocument();
    expect(within(headline).getByText('23,289')).toBeInTheDocument();
    expect(within(headline).getByText('person-hours')).toBeInTheDocument();

    const months = screen.getByRole('table', { name: 'Units by month' });
    expect(within(months).getByRole('columnheader', { name: 'Lost: RM/PM shortage (units)' })).toBeInTheDocument();
    expect(within(months).getByRole('row', { name: /Dec-26 200 190 10 5 0 5/ })).toBeInTheDocument();

    // chart 1 of 2: the fill rate by month, one bar per month, with the sheet's own figure
    const fill = screen.getByRole('group', { name: 'Fill rate by month' });
    expect(within(fill).getByRole('listitem', { name: 'Nov-26: fill rate 90.0 %' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Lost units by cause, whole horizon' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('fill-chart-toggle'));
    const table = screen.getByRole('table', { name: 'Fill rate by month' });
    expect(within(table).getByRole('row', { name: /Dec-26 95.0 %/ })).toBeInTheDocument();

    const mp = screen.getByRole('table', { name: 'Additional manpower at the peak month' });
    expect(within(mp).getByText('82.2')).toBeInTheDocument();
    expect(within(mp).getAllByText('people')).toHaveLength(2);
    expect(screen.getByRole('table', { name: 'SKUs at zero days of cover, by month' })).toBeInTheDocument();

    const checks = screen.getByRole('table', { name: 'Solver checks' });
    expect(within(checks).getByText('Needs review')).toBeInTheDocument();
    expect(within(checks).queryByText('REVIEW')).not.toBeInTheDocument();
    expect(screen.getByText('Where these numbers come from')).toBeInTheDocument();
    expect(screen.queryByTestId('preview-notice')).not.toBeInTheDocument();
    expect(screen.getByText('Full run (workbook)')).toBeInTheDocument();
  });

  it('offers the workbook download as a plain same-origin link', async () => {
    renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL));
    const link = await screen.findByTestId('download-workbook');
    expect(link).toHaveAttribute('href', '/api/runs/download?run=nov_reference%2Fconstrained');
  });

  it('asks the API for the run it was given', async () => {
    const { api } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL));
    await screen.findByRole('list', { name: 'Key figures' });
    expect(api.callsTo('GET /runs/summary')[0]?.search.get('run')).toBe('nov_reference/constrained');
  });

  it('shows the API error with a retry when the summary fails', async () => {
    const { api, user } = renderApp(FULL, ME_VIEWER, routes({ detail: 'x' }));
    api.set('GET /runs/summary', { status: 400, json: { detail: 'unknown run' } });
    expect((await screen.findAllByText('unknown run')).length).toBeGreaterThan(0);
    api.set('GET /runs/summary', { json: SUMMARY_FULL });
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('list', { name: 'Key figures' })).toBeInTheDocument();
  });

  it('asks the user to choose a run when none is given and switches when one is picked', async () => {
    const { api, user } = renderApp('/run', ME_VIEWER, routes(SUMMARY_FULL));
    expect(await screen.findByText(/Choose a run above/)).toBeInTheDocument();
    const select = await screen.findByLabelText('Run');
    await waitFor(() => expect(within(select).getAllByRole('option').length).toBeGreaterThan(1));
    await user.selectOptions(select, 'nov_reference/constrained');
    expect(await screen.findByRole('list', { name: 'Key figures' })).toBeInTheDocument();
    expect(api.callsTo('GET /runs/summary')).toHaveLength(1);
    await user.selectOptions(screen.getByLabelText('Run'), '');
    expect(await screen.findByText(/Choose a run above/)).toBeInTheDocument();
  });
});

describe('Run detail: sheet viewer', () => {
  it('shows the Dashboard first (raw cells) and pages through it with row windows', async () => {
    const { api, user } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL));
    expect(await screen.findByLabelText('Sheet')).toHaveValue('Dashboard');
    const table = await screen.findByRole('table', { name: 'Sheet cells' });
    expect(within(table).getByText('Planner Dashboard')).toBeInTheDocument();
    expect(within(table).getByText('12,345.50')).toBeInTheDocument();
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Row', 'B', 'C', 'M']);
    expect(screen.queryByTestId('material-banner')).not.toBeInTheDocument();
    expect(api.callsTo('POST /runs/sheet')[0]?.body).toMatchObject({ run: 'nov_reference/constrained', sheet: 'Dashboard', row_from: 1, row_to: 50 });
    expect(screen.getByText('Page 1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => expect(api.callsTo('POST /runs/sheet')[1]?.body).toMatchObject({ row_from: 51, row_to: 100 }));
    expect(await screen.findByText('Page 2')).toBeInTheDocument();
  });

  it('stops paging a raw sheet when there are no more rows', async () => {
    renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, { json: { ...SHEET_RAW, rows: [] } }));
    expect(await screen.findByText('No cells in this range.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  });

  it('puts the exact material banner above every material sheet, then pages and hides columns', async () => {
    const { user } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, ({ body }) => ((body as { sheet: string }).sheet === 'Material_Bottlenecks' ? { json: SHEET_TABLE } : { json: SHEET_RAW })));
    await user.selectOptions(await screen.findByLabelText('Sheet'), 'Material_Bottlenecks');
    const banner = await screen.findByTestId('material-banner');
    expect(banner).toHaveTextContent(BANNER);
    expect(banner.textContent).toBe(BANNER);
    const table = await screen.findByRole('table', { name: 'Sheet rows' });
    expect(banner.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(table).getAllByRole('row')).toHaveLength(26);
    expect(within(table).getByText('10010670')).toBeInTheDocument();
    expect(within(table).getByText('132,256.50')).toBeInTheDocument();
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(screen.getByTestId('sheet-counts')).toHaveTextContent('30 rows in the sheet; 30 loaded.');

    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(within(screen.getByRole('table', { name: 'Sheet rows' })).getAllByRole('row')).toHaveLength(6);
    await user.click(screen.getByRole('button', { name: 'Previous' }));

    await user.click(screen.getByText(/Columns \(4 of 4 shown\)/));
    await user.click(screen.getByLabelText('Description'));
    expect(within(screen.getByRole('table', { name: 'Sheet rows' })).queryByRole('columnheader', { name: 'Description' })).not.toBeInTheDocument();
    expect(screen.getByText(/Columns \(3 of 4 shown\)/)).toBeInTheDocument();
    await user.click(screen.getByLabelText('Description'));
    expect(screen.getByText(/Columns \(4 of 4 shown\)/)).toBeInTheDocument();
  });

  it('shows the banner for Component_Traceability even if the API forgot to send it', async () => {
    const { user } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, { json: { ...SHEET_TABLE, banner: undefined, sheet: 'Component_Traceability' } }));
    await user.selectOptions(await screen.findByLabelText('Sheet'), 'Component_Traceability');
    expect(await screen.findByTestId('material-banner')).toHaveTextContent(BANNER);
  });

  it('uses the banner the API sends for a sheet the UI did not know was a material view', async () => {
    renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, { json: { ...SHEET_RAW, banner: 'Material view from the API' } }));
    expect(await screen.findByTestId('material-banner')).toHaveTextContent('Material view from the API');
  });

  it('says when the API capped the rows', async () => {
    const { user } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, ({ body }) => ((body as { sheet: string }).sheet === 'Loss_Explainer' ? { json: { ...SHEET_TABLE, sheet: 'Loss_Explainer', banner: undefined, matched: 900, truncated: true } } : { json: SHEET_RAW })));
    await user.selectOptions(await screen.findByLabelText('Sheet'), 'Loss_Explainer');
    expect(await screen.findByTestId('sheet-counts')).toHaveTextContent('900 rows in the sheet; 30 loaded. The API returns at most 500 rows');
    expect(screen.queryByTestId('material-banner')).not.toBeInTheDocument();
  });

  it('shows an empty table sheet and an API error for a missing sheet', async () => {
    const { api, user } = renderApp(FULL, ME_VIEWER, routes(SUMMARY_FULL, { json: { ...SHEET_TABLE, rows: [], matched: 0, banner: undefined, sheet: 'Loss_Explainer' } }));
    await user.selectOptions(await screen.findByLabelText('Sheet'), 'Loss_Explainer');
    expect(await screen.findByText('This sheet has no rows.')).toBeInTheDocument();
    api.set('POST /runs/sheet', { status: 400, json: { detail: "no sheet 'Cover_Bands'" } });
    await user.selectOptions(screen.getByLabelText('Sheet'), 'Cover_Bands');
    expect((await screen.findAllByText("no sheet 'Cover_Bands'")).length).toBeGreaterThan(0);
  });
});

describe('Run detail: preview run', () => {
  it('is labelled as a preview, has no sheets and no download, and shows no cause columns', async () => {
    renderApp(PREVIEW, ME_VIEWER, routes(SUMMARY_PREVIEW));
    const notice = await screen.findByTestId('preview-notice');
    expect(notice).toHaveTextContent('Preview (summary only, no workbook, no cause buckets)');
    expect(notice).toHaveTextContent('Confirm with a full run.');
    expect(screen.getAllByText('Preview (summary only, no workbook, no cause buckets)').length).toBeGreaterThan(0);
    expect(screen.queryByTestId('download-workbook')).not.toBeInTheDocument();
    expect(screen.queryByTestId('sheet-viewer')).not.toBeInTheDocument();
    expect(screen.getByTestId('no-sheets')).toBeInTheDocument();
    const months = screen.getByRole('table', { name: 'Units by month' });
    expect(within(months).queryByRole('columnheader', { name: /RM\/PM/ })).not.toBeInTheDocument();
    expect(screen.queryByText('Lost units by cause')).not.toBeInTheDocument();
    expect(screen.queryByText('Solver checks')).not.toBeInTheDocument();
    expect(screen.getAllByText(/syn_prev, Constrained/).length).toBeGreaterThan(0);
  });

  it('puts the material banner above the preview material block', async () => {
    renderApp(PREVIEW, ME_VIEWER, routes(SUMMARY_PREVIEW));
    const banner = await screen.findByTestId('material-banner');
    expect(banner.textContent).toBe(BANNER);
    const table = screen.getByRole('table', { name: 'Material summary' });
    expect(within(table).getByText('Components checked')).toBeInTheDocument();
    expect(within(table).getByText('Something new')).toBeInTheDocument();
    expect(banner.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('copes with a summary without horizon text, by-month rows or a note', async () => {
    renderApp(PREVIEW, ME_VIEWER, routes({ ...SUMMARY_PREVIEW, note: undefined, summary: { ...SUMMARY_PREVIEW.summary, horizon_text: undefined, horizon: ['Nov-26', 'Jan-27'] } }));
    const headline = await screen.findByRole('table', { name: 'Headline figures' });
    expect(within(headline).getByText('Nov-26, Jan-27')).toBeInTheDocument();
    expect(screen.getByRole('row', { name: /Jan-27 — — —/ })).toBeInTheDocument();
  });
});
