import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import type { CompareResult, RunSummary } from '../api/types';
import { stepOf } from '../lib/flow';
import { BeforeAfterChart } from './BeforeAfterChart';
import { FillByMonthChart } from './FillByMonthChart';
import { FlowNext } from './FlowNext';
import { FlowStepper } from './FlowStepper';

const SUMMARY = {
  horizon: ['Dec-26', 'Jan-27'],
  by_month: { 'Dec-26': { fill_pct: 94.3 }, 'Jan-27': { fill_pct: 99.5 } },
} as unknown as RunSummary;

const COMPARE = {
  labels: ['before', 'after'],
  months_compared: ['Dec-26', 'Jan-27'],
  by_month: {
    'Dec-26': { fill_pct: { before: 95, after: 90, delta: -5 } },
    'Jan-27': { fill_pct: { before: 100, after: 100, delta: 0 } },
  },
} as unknown as CompareResult;

describe('guided flow', () => {
  it('marks the current step, shows earlier steps as done and links every step', () => {
    render(
      <MemoryRouter>
        <FlowStepper current={3} />
      </MemoryRouter>,
    );
    expect(screen.getAllByRole('link')).toHaveLength(4);
    expect(screen.getByRole('link', { name: /Plan/ })).toHaveAttribute('aria-current', 'step');
    expect(screen.getByRole('link', { name: /Step 1 .done./ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Step 4/ })).not.toHaveAttribute('aria-current');
  });

  it('offers Back and Next, and no Next on the last step', () => {
    const { rerender } = render(
      <MemoryRouter>
        <FlowNext current={1} />
      </MemoryRouter>,
    );
    expect(screen.queryByText(/Back:/)).not.toBeInTheDocument();
    expect(screen.getByTestId('flow-next-link')).toHaveTextContent('Next: Run');
    rerender(
      <MemoryRouter>
        <FlowNext current={2} nextTo="/run?run=a%2Fb" disabledReason="Open a finished run in the next step." />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('flow-next-link')).toHaveAttribute('href', '/run?run=a%2Fb');
    expect(screen.getByText('Open a finished run in the next step.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back: Upload and check' })).toBeInTheDocument();
    rerender(
      <MemoryRouter>
        <FlowNext current={4} />
      </MemoryRouter>,
    );
    expect(screen.queryByTestId('flow-next-link')).not.toBeInTheDocument();
  });

  it('finds the step for a page and nothing for a history page', () => {
    expect(stepOf('/inputs')?.n).toBe(1);
    expect(stepOf('/run')?.n).toBe(3);
    expect(stepOf('/whatif')?.n).toBe(4);
    expect(stepOf('/audit')).toBeUndefined();
  });
});

describe('FillByMonthChart', () => {
  it('draws one bar per month at the width of the sheet figure and offers the same numbers as a table', async () => {
    render(<FillByMonthChart summary={SUMMARY} />);
    const bars = screen.getAllByTestId('fill-bar');
    expect(bars.map((b) => b.style.width)).toEqual(['94.3%', '99.5%']);
    expect(screen.getByRole('listitem', { name: 'Dec-26: fill rate 94.3 %' })).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('fill-chart-toggle'));
    const table = screen.getByRole('table', { name: 'Fill rate by month' });
    expect(within(table).getByText('99.5 %')).toBeInTheDocument();
    expect(screen.queryByTestId('fill-chart')).not.toBeInTheDocument();
  });

  it('shows nothing when the run carries no monthly fill rate', () => {
    const { container } = render(<FillByMonthChart summary={{ horizon: ['Dec-26'], by_month: { 'Dec-26': {} } } as unknown as RunSummary} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('BeforeAfterChart', () => {
  it('shows before and after per month with a legend and a table view', async () => {
    render(<BeforeAfterChart compare={COMPARE} />);
    expect(screen.getByRole('list', { name: 'Legend' })).toHaveTextContent('Before the change');
    expect(screen.getByRole('listitem', { name: 'Dec-26: before 95.0 %, after 90.0 %' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show as table' }));
    const table = screen.getByRole('table', { name: 'Fill rate by month, before and after' });
    expect(within(table).getByRole('row', { name: /Dec-26 95.0 % 90.0 %/ })).toBeInTheDocument();
  });

  it('shows nothing when no month has a fill rate', () => {
    const { container } = render(<BeforeAfterChart compare={{ labels: ['before', 'after'], months_compared: ['Dec-26'], by_month: {} } as unknown as CompareResult} />);
    expect(container).toBeEmptyDOMElement();
  });
});
