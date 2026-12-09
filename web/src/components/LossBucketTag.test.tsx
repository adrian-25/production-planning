import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { SheetTable } from '../api/types';
import { bucketOfCause, bucketOfText } from '../lib/labels';
import { LossBucketTag, LossLegend } from './LossBucketTag';
import { SheetTableView } from './SheetTableView';

describe('loss bucket mapping', () => {
  it('maps the Loss_Explainer wording to the Dashboard colours', () => {
    expect(bucketOfText('SUPPLY — RM/PM shortage in lead time')).toBe('rm_pm');
    expect(bucketOfText('ALLOCATION — RM/PM used up by other SKUs')).toBe('rm_pm');
    expect(bucketOfText('CAPACITY — plant at cap')).toBe('capacity');
    expect(bucketOfText('DATA — no PPP')).toBe('data');
    expect(bucketOfText('something else')).toBeNull();
    expect(bucketOfText(12)).toBeNull();
  });
  it('maps the summary cause keys', () => {
    expect(bucketOfCause('lost_rm_pm')).toBe('rm_pm');
    expect(bucketOfCause('lost_capacity')).toBe('capacity');
    expect(bucketOfCause('lost_data_other')).toBe('data');
    expect(bucketOfCause('lost')).toBeNull();
  });
});

describe('loss bucket display', () => {
  it('prints the name next to the colour, so colour is never the only signal', () => {
    render(<LossBucketTag bucket="capacity">CAPACITY — plant at cap</LossBucketTag>);
    const tag = screen.getByText('CAPACITY — plant at cap');
    expect(tag).toHaveAttribute('data-bucket', 'capacity');
    expect(tag).toHaveClass('bucket--capacity');
  });
  it('the legend names all three colours', () => {
    render(<LossLegend />);
    const legend = screen.getByTestId('loss-legend');
    expect(legend).toHaveTextContent('RM/PM shortage');
    expect(legend).toHaveTextContent('No capacity');
    expect(legend).toHaveTextContent('Data gap or not planned');
  });
  it('colours the Bucket column of a sheet and shows the legend; other sheets get neither', () => {
    const sheet: SheetTable = {
      kind: 'table',
      sheet: 'Loss_Explainer',
      columns: ['SKU Code', 'Bucket'],
      rows: [
        { row: 6, 'SKU Code': '40049328', Bucket: 'DATA — no PPP' },
        { row: 7, 'SKU Code': '40049334', Bucket: 'SUPPLY — RM/PM shortage in lead time' },
      ],
      matched: 2,
      truncated: false,
    } as unknown as SheetTable;
    const { rerender } = render(<SheetTableView result={sheet} />);
    expect(screen.getByTestId('loss-legend')).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Sheet rows' });
    expect(within(table).getByText('DATA — no PPP')).toHaveAttribute('data-bucket', 'data');
    expect(within(table).getByText('SUPPLY — RM/PM shortage in lead time')).toHaveAttribute('data-bucket', 'rm_pm');
    rerender(<SheetTableView result={{ ...sheet, columns: ['SKU Code'], rows: [{ row: 6, 'SKU Code': '40049328' }] } as unknown as SheetTable} />);
    expect(screen.queryByTestId('loss-legend')).not.toBeInTheDocument();
  });
});
