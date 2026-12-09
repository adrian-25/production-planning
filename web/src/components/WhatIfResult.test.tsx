import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { WhatIfResult as Result } from '../api/types';
import { CHANGE_DETAIL, COMPARE, ME_VIEWER } from '../test/fixtures';
import { renderApp } from '../test/render';

const ID = '20261203-214741-a98b5a';
const APPLIED = { ...CHANGE_DETAIL, status: 'applied', approved_by: 'approver1', output_path: 'C:/x/Nov26_v1.xlsx', assumptions: ['The receipt arrives in March, in full.'] };
const PATH = `/changes?change=${ID}`;
const LIST = { 'GET /changes': { json: [] } };

function routes(result: Partial<Result>) {
  return {
    ...LIST,
    [`GET /changes/${ID}`]: { json: APPLIED },
    [`GET /changes/${ID}/result`]: { json: { state: 'ready', change: APPLIED, pairs: [], missing: [], ...result } },
  };
}

const FULL_PAIR = {
  mode: 'constrained',
  before_run: 'nov_base/constrained',
  after_run: 'nov_delay/constrained',
  before_kind: 'full' as const,
  after_kind: 'full' as const,
  compare: { ...COMPARE, note: undefined },
  after_bottlenecks: [
    { code: '10010670', description: 'PP BOBBIN', released_if_fixed_alone: 135501 },
    { code: '10010432', description: 'TIARA COL 60', released_if_fixed_alone: 55939 },
  ],
};

describe('What-if result', () => {
  it('shows the assumptions and, for full runs, the before and after with the named limiting materials', async () => {
    renderApp(PATH, ME_VIEWER, routes({ pairs: [FULL_PAIR] }));
    expect(await screen.findByTestId('change-assumptions')).toHaveTextContent('The receipt arrives in March, in full.');
    const pair = await screen.findByTestId('whatif-constrained');
    expect(within(pair).getByTestId('compare-headline')).toHaveTextContent('Fill 95.90 % -> 95.57 %');
    expect(within(pair).getByRole('link', { name: 'Open in Compare' })).toHaveAttribute('href', '/compare?before=nov_base%2Fconstrained&after=nov_delay%2Fconstrained');
    const table = within(pair).getByRole('table', { name: 'Materials that limit the new plan' });
    expect(within(table).getByText('PP BOBBIN')).toBeInTheDocument();
    expect(within(table).getByText('135,501')).toBeInTheDocument();
    expect(within(pair).getAllByTestId('material-banner')[0]).toHaveTextContent('NOT A RE-OPTIMIZED PROCUREMENT PLAN');
    expect(within(pair).queryByTestId('whatif-preview-note')).not.toBeInTheDocument();
  });

  it('says a preview pair carries no causes or material names', async () => {
    renderApp(PATH, ME_VIEWER, routes({ pairs: [{ ...FULL_PAIR, before_kind: 'preview', after_kind: 'preview', after_bottlenecks: undefined }] }));
    expect(await screen.findByTestId('whatif-preview-note')).toHaveTextContent('Start a full run on both inputs');
    expect(screen.queryByRole('table', { name: 'Materials that limit the new plan' })).not.toBeInTheDocument();
  });

  it('tells the planner which run is missing', async () => {
    renderApp(PATH, ME_VIEWER, routes({ state: 'one_side', missing: [{ mode: 'constrained', needs: 'new version' }] }));
    expect(await screen.findByTestId('whatif-missing')).toHaveTextContent('There is a Constrained run on one input but not on the new version');
  });

  it('tells the planner no run exists yet', async () => {
    renderApp(PATH, ME_VIEWER, routes({ state: 'no_runs' }));
    expect(await screen.findByTestId('whatif-no-runs')).toHaveTextContent('No run has been made yet');
  });

  it('is not shown for a change that is still pending', async () => {
    renderApp(PATH, ME_VIEWER, { ...LIST, [`GET /changes/${ID}`]: { json: CHANGE_DETAIL } });
    await screen.findByText(/Proposed by planner1/);
    expect(screen.queryByTestId('whatif-result')).not.toBeInTheDocument();
  });
});
