/*
 * Kind: component
 * Purpose: a card for a loss chart: title, a one-line reading, the chart, the colour legend, and a button that swaps the chart for the
 *          same figures as a table (the table is the full-detail, keyboard-and-screen-reader route).
 * Used by: LossByMonthChart, LossByCauseChart.
 */
import { useState, type ReactNode } from 'react';
import { XButton, XCard } from '../ui';
import { LossLegend } from './LossBucketTag';

export interface LossChartCardProps {
  title: string;
  reading: string;
  chart: ReactNode;
  table: ReactNode;
}

export function LossChartCard({ title, reading, chart, table }: LossChartCardProps) {
  const [asTable, setAsTable] = useState(false);
  return (
    <XCard title={title} level={3}>
      <p className="chart-reading">{reading}</p>
      {asTable ? table : chart}
      <div className="chart-foot">
        <LossLegend />
        <XButton variant="ghost" onClick={() => setAsTable((v) => !v)} data-testid="chart-table-toggle">
          {asTable ? 'Show as chart' : 'Show as table'}
        </XButton>
      </div>
    </XCard>
  );
}
