import { screen, waitFor } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BANNER, ME_APPROVER, RUNS, SHEET_TABLE, SUMMARY_FULL } from '../test/fixtures';
import { renderApp } from '../test/render';
import { ASSISTANT_OPEN_KEY } from './AssistantSidebar';

const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
const END = 'event: end\ndata: {}\n\n';
const MESSAGES = 'POST /assistant/sessions/s1/messages';
const base = {
  'POST /assistant/sessions': { json: { id: 's1', role: 'approver', input_path: 'fixtures/inputs/SYNTHETIC_Dec26_input.xlsx' } },
  'GET /runs': { json: RUNS },
  'GET /runs/summary': { json: SUMMARY_FULL },
  'POST /runs/sheet': { json: SHEET_TABLE },
  'GET /audit': { json: [] },
  'GET /audit/verify': { json: { ok: true, events: 0 } },
};

async function ask(user: ReturnType<typeof renderApp>['user'], text: string) {
  await user.type(await screen.findByTestId('assistant-input'), text);
  await user.click(screen.getByTestId('assistant-send'));
}

describe('assistant knows the page', () => {
  it('sends the current screen, run, sheet and filter with each question', async () => {
    window.sessionStorage.setItem(ASSISTANT_OPEN_KEY, '1');
    const { api, user } = renderApp('/run?run=nov_reference%2Fconstrained&sheet=Material_Bottlenecks&fcol=Description&fval=BOBBIN&fop=contains', ME_APPROVER, {
      ...base,
      [MESSAGES]: { stream: [sse('text', { type: 'text', text: 'ok' }), END] },
    });
    await ask(user, 'what is in this table?');
    await waitFor(() => expect(api.callsTo(MESSAGES)).toHaveLength(1));
    expect(api.callsTo(MESSAGES)[0]?.body).toEqual({
      text: 'what is in this table?',
      page: { path: '/run', params: { run: 'nov_reference/constrained', sheet: 'Material_Bottlenecks', fcol: 'Description', fval: 'BOBBIN', fop: 'contains' } },
    });
  });
});

describe('assistant opens pages for the user', () => {
  it('follows a navigate event to a known screen and says so in the chat', async () => {
    window.sessionStorage.setItem(ASSISTANT_OPEN_KEY, '1');
    const { user } = renderApp('/audit', ME_APPROVER, {
      ...base,
      [MESSAGES]: {
        stream: [
          sse('tool', { type: 'tool', name: 'navigate_ui', input: {} }),
          sse('navigate', { type: 'navigate', url: '/run?run=nov_reference%2Fconstrained&sheet=Material_Bottlenecks', screen: 'run' }),
          END,
        ],
      },
    });
    await ask(user, 'show me the bottlenecks');
    expect(await screen.findByRole('heading', { level: 1, name: 'Plan' })).toBeInTheDocument();
    expect(await screen.findByTestId('chat-opened')).toHaveTextContent('Opened /run');
    expect(await screen.findByLabelText('Sheet')).toHaveValue('Material_Bottlenecks');
  });

  it('refuses an address that is not an app screen', async () => {
    window.sessionStorage.setItem(ASSISTANT_OPEN_KEY, '1');
    const { user } = renderApp('/audit', ME_APPROVER, {
      ...base,
      [MESSAGES]: { stream: [sse('navigate', { type: 'navigate', url: 'https://evil.example/x', screen: 'run' }), sse('text', { type: 'text', text: 'done' }), END] },
    });
    await ask(user, 'go somewhere');
    await screen.findByText('done');
    expect(screen.queryByTestId('chat-opened')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Audit' })).toBeInTheDocument();
  });
});

describe('assistant shows the Excel files it made', () => {
  it('renders an artifact event as a same-origin download link', async () => {
    window.sessionStorage.setItem(ASSISTANT_OPEN_KEY, '1');
    const { user } = renderApp('/runs', ME_APPROVER, {
      ...base,
      [MESSAGES]: { stream: [sse('artifact', { type: 'artifact', name: '20261204-120000-abc123-Bottlenecks.xlsx', title: 'Bottlenecks Nov', rows: 14 }), END] },
    });
    await ask(user, 'export it');
    const link = await screen.findByTestId('artifact-download');
    expect(link).toHaveAttribute('href', '/api/artifacts/download?name=20261204-120000-abc123-Bottlenecks.xlsx');
    expect(screen.getByTestId('chat-artifact')).toHaveTextContent('Bottlenecks Nov (14 rows)');
  });
});

describe('Run detail filter from the address', () => {
  it('asks the API for the filtered rows, shows what is filtered and clears it', async () => {
    const { api, user } = renderApp('/run?run=nov_reference%2Fconstrained&sheet=Material_Bottlenecks&fcol=Description&fval=BOBBIN&fop=contains', ME_APPROVER, base);
    expect(await screen.findByTestId('sheet-filter')).toHaveTextContent('Filtered: Description contains BOBBIN');
    await waitFor(() => expect(api.callsTo('POST /runs/sheet').length).toBeGreaterThan(0));
    expect((api.callsTo('POST /runs/sheet')[0]?.body as { filters: unknown }).filters).toEqual([{ column: 'Description', op: 'contains', value: 'BOBBIN' }]);
    expect(screen.getByText(BANNER)).toBeInTheDocument();
    await user.click(screen.getByTestId('sheet-filter-clear'));
    await waitFor(() => expect(screen.queryByTestId('sheet-filter')).not.toBeInTheDocument());
    const last = api.callsTo('POST /runs/sheet').at(-1)?.body as { filters?: unknown; sheet: string };
    expect(last.filters).toBeUndefined();
    expect(last.sheet).toBe('Material_Bottlenecks');
  });

  it('falls back to the first sheet when the address names one that is not offered', async () => {
    renderApp('/run?run=nov_reference%2Fconstrained&sheet=IN_Demand', ME_APPROVER, base);
    expect(await screen.findByLabelText('Sheet')).toHaveValue('Dashboard');
  });
});

describe('Compare opened from the address', () => {
  it('runs the comparison it was given without another click', async () => {
    const { api } = renderApp('/compare?before=nov_reference%2Fconstrained&after=syn_prev%5Bpreview%5D%2Fconstrained', ME_APPROVER, {
      ...base,
      'POST /compare': { json: { plan_mode: 'CONSTRAINED', labels: ['before', 'after'], sources: ['output_workbook', 'preview'], headline: 'Fill 95.90 % -> 95.57 %', fill_pct: { before: 1, after: 2, delta_points: 1 }, demand_total: { before: 1, after: 1, delta: 0 }, production_total: { before: 1, after: 1, delta: 0 }, shortfall_total: { before: 1, after: 1, delta: 0 }, overtime_person_hours: { before: 1, after: 1, delta: 0 }, lost_by_cause: {}, additional_mp_peak: {}, months_compared: [], by_month: {}, skus_at_zero_days: {} } },
    });
    expect(await screen.findByTestId('compare-headline')).toHaveTextContent('Fill 95.90 %');
    expect(api.callsTo('POST /compare')[0]?.body).toMatchObject({ before: 'nov_reference/constrained', after: 'syn_prev[preview]/constrained' });
  });
});
