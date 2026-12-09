import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { axisLabel, niceMax, ticksFor, widthPct } from '../lib/chartScale';
import { leverTiles } from '../lib/kpis';
import { SUMMARY_FULL, SUMMARY_PREVIEW } from '../test/fixtures';
import { KpiStrip } from './KpiStrip';
import { LossByCauseChart } from './LossByCauseChart';
import { LossByMonthChart } from './LossByMonthChart';

const S = SUMMARY_FULL.summary;

describe('chart scale', () => {
  it('rounds the axis maximum up to a clean number', () => {
    expect(niceMax(0)).toBe(1);
    expect(niceMax(Number.NaN)).toBe(1);
    expect(niceMax(9)).toBe(10);
    expect(niceMax(1_374_132)).toBe(2_000_000);
    expect(niceMax(570_559)).toBe(1_000_000);
    expect(niceMax(120)).toBe(200);
    expect(niceMax(2_300)).toBe(4_000);
  });
  it('gives three ticks and labels them in one style', () => {
    expect(ticksFor(400)).toEqual([0, 200, 400]);
    expect(axisLabel(1_000, 3_000)).toBe('1,000');
    expect(axisLabel(20_000, 60_000)).toBe('20K');
    expect(axisLabel(1_500_000, 3_000_000)).toBe('1.5M');
  });
  it('turns a value into a width and never goes negative', () => {
    expect(widthPct(50, 200)).toBe(25);
    expect(widthPct(null, 200)).toBe(0);
    expect(widthPct(-5, 200)).toBe(0);
    expect(widthPct(900, 200)).toBe(100);
  });
});

describe('lever tiles', () => {
  it('shows the levers the summary carries, in plain words, with values straight from the summary', () => {
    const tiles = leverTiles(S);
    expect(tiles.map((t) => t.id)).toEqual(['fill', 'shortfall', 'rm_pm', 'capacity', 'data', 'overtime', 'mp', 'zero']);
    expect(tiles.find((t) => t.id === 'rm_pm')?.value).toBe('9');
    expect(tiles.find((t) => t.id === 'mp')).toMatchObject({ value: '82.2', note: 'Peak month, BML' });
    expect(tiles.find((t) => t.id === 'zero')).toMatchObject({ value: '42', note: 'Dec-26' });
  });
  it('drops the cause tiles for a preview says "None" for an empty manpower list, and a dash when every value is missing', () => {
    const tiles = leverTiles({ ...SUMMARY_PREVIEW.summary, additional_mp_peak: {}, skus_at_zero_days: { 'Nov-26': null } });
    expect(tiles.map((t) => t.id)).toEqual(['fill', 'shortfall', 'overtime', 'mp', 'zero']);
    expect(tiles.find((t) => t.id === 'mp')?.value).toBe('None');
    expect(tiles.find((t) => t.id === 'zero')?.value).toBe('—');
  });
  it('renders the tiles with a colour edge only on loss tiles', () => {
    render(<KpiStrip summary={S} />);
    const strip = screen.getByRole('list', { name: 'Key figures' });
    expect(within(strip).getAllByRole('listitem')).toHaveLength(8);
    expect(screen.getByTestId('kpi-capacity')).toHaveClass('kpi--capacity');
    expect(screen.getByTestId('kpi-fill')).not.toHaveClass('kpi--capacity');
    expect(within(screen.getByTestId('kpi-data')).getByText('Lost to data gap or not planned')).toBeInTheDocument();
  });
});

describe('lost units by month', () => {
  it('draws one bar per month, split by bucket, and says which month is worst', () => {
    render(<LossByMonthChart summary={S} />);
    expect(screen.getByText(/loses the most/)).toBeInTheDocument();
    const rows = within(screen.getByRole('group', { name: 'Lost units by month and cause' })).getAllByRole('listitem');
    expect(rows).toHaveLength(2);
    expect(rows[1]).toHaveAccessibleName(/Dec-26: 10 units lost/);
    expect(rows[1]!.querySelectorAll('[data-bucket]')).toHaveLength(2);
  });
  it('swaps to a table with the same figures and back', async () => {
    render(<LossByMonthChart summary={S} />);
    await userEvent.click(screen.getByTestId('chart-table-toggle'));
    const table = screen.getByRole('table', { name: 'Lost units by month and cause' });
    expect(within(table).getByRole('row', { name: /Dec-26 10 5 0 5/ })).toBeInTheDocument();
    expect(screen.queryByTestId('loss-bars')).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId('chart-table-toggle'));
    expect(screen.getByTestId('loss-bars')).toBeInTheDocument();
  });
  it('shows a tooltip with every bucket on hover and removes it on leave', () => {
    render(<LossByMonthChart summary={S} />);
    const row = screen.getAllByRole('listitem')[1]!;
    fireEvent.pointerMove(row, { clientX: 40, clientY: 10 });
    const tip = screen.getByTestId('loss-tip');
    expect(tip).toHaveTextContent('Dec-26');
    expect(tip).toHaveTextContent('RM/PM shortage: 5');
    expect(tip).toHaveTextContent('Data gap or not planned: 5');
    fireEvent.pointerLeave(screen.getByTestId('loss-bars'));
    expect(screen.queryByTestId('loss-tip')).not.toBeInTheDocument();
  });
  it('says so when nothing was lost', () => {
    render(<LossByMonthChart summary={{ ...S, by_month: { 'Nov-26': { lost: 0, lost_rm_pm: 0, lost_capacity: 0, lost_data_other: 0 } }, horizon: ['Nov-26'] }} />);
    expect(screen.getByText('No lost units in any month.')).toBeInTheDocument();
    expect(document.querySelectorAll('.lossbars__seg[data-bucket]')).toHaveLength(0);
  });
});

describe('lost units by cause', () => {
  it('ranks the causes largest first and names the largest', () => {
    render(<LossByCauseChart causes={S.lost_by_cause!} />);
    expect(screen.getByText(/The largest cause is Data gap or not planned, 10 units/)).toBeInTheDocument();
    const rows = within(screen.getByRole('group', { name: 'Lost units by cause, whole horizon' })).getAllByRole('listitem');
    expect(rows.map((r) => r.querySelector('.lossbars__label')?.textContent)).toEqual(['Lost: data gap or not planned', 'Lost: RM/PM shortage', 'Lost: no capacity']);
  });
  it('keeps the cause table one click away', async () => {
    render(<LossByCauseChart causes={S.lost_by_cause!} />);
    await userEvent.click(screen.getByTestId('chart-table-toggle'));
    const table = screen.getByRole('table', { name: 'Lost units by cause, whole horizon' });
    expect(within(table).getByText('Lost: no capacity')).toBeInTheDocument();
  });
  it('ignores unknown keys and handles an all-zero run', () => {
    render(<LossByCauseChart causes={{ lost_rm_pm: 0, lost_capacity: null, mystery: 5 }} />);
    expect(screen.getByText('No lost units in this run.')).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
  });
});

describe('review fixes', () => {
  it('shows a dash, not "None", when the summary lists manpower or zero-cover entries with no values', () => {
    const tiles = leverTiles({ ...S, additional_mp_peak: { BML: null }, skus_at_zero_days: { 'Nov-26': null } });
    expect(tiles.find((t) => t.id === 'mp')).toMatchObject({ value: '—', unit: 'not available in this run' });
    expect(tiles.find((t) => t.id === 'zero')).toMatchObject({ value: '—' });
  });
  it('labels a tiny axis with halves, not repeated whole numbers', () => {
    expect(ticksFor(1).map((t) => axisLabel(t, 1))).toEqual(['0', '0.5', '1']);
    expect(ticksFor(5).map((t) => axisLabel(t, 5))).toEqual(['0', '2.5', '5']);
  });
  it('keeps a bar inside its track when the segments add up to more than the printed total', () => {
    render(<LossByMonthChart summary={{ ...S, horizon: ['Nov-26'], by_month: { 'Nov-26': { lost: null, lost_rm_pm: 300, lost_capacity: 100, lost_data_other: 100 } } }} />);
    const widths = [...document.querySelectorAll<HTMLElement>('.lossbars__seg')].map((e) => parseFloat(e.style.width));
    expect(widths.reduce((a, b) => a + b, 0)).toBeLessThanOrEqual(100);
  });
});
