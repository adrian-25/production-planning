/*
 * Kind: component
 * Purpose: lost units in each month of the horizon, one bar per month split by cause bucket, with the same figures as a table behind
 *          the "Show as table" button. Months are the run's own horizon labels; values are the API's by_month, unchanged.
 * Used by: RunKpis.
 */
import type { RunSummary } from '../api/types';
import { formatNumber } from '../lib/format';
import { LossBars, type LossRow } from './LossBars';
import { LossChartCard } from './LossChartCard';
import { XTable } from '../ui';

export function LossByMonthChart({ summary }: { summary: RunSummary }) {
  const rows: LossRow[] = summary.horizon.map((m) => {
    const f = summary.by_month[m] ?? {};
    return {
      key: m,
      label: m,
      total: f.lost ?? null,
      segments: [
        { bucket: 'rm_pm', value: f.lost_rm_pm ?? null },
        { bucket: 'capacity', value: f.lost_capacity ?? null },
        { bucket: 'data', value: f.lost_data_other ?? null },
      ],
    };
  });
  const worst = rows.reduce<LossRow | null>((a, r) => ((r.total ?? 0) > (a?.total ?? -1) ? r : a), null);
  const reading = worst && (worst.total ?? 0) > 0 ? `${worst.label} loses the most: ${formatNumber(worst.total)} units.` : 'No lost units in any month.';
  return (
    <LossChartCard
      title="Lost units by month"
      reading={reading}
      chart={<LossBars rows={rows} ariaLabel="Lost units by month and cause" />}
      table={
        <XTable
          caption="Lost units by month and cause"
          columns={[
            { key: 'label', header: 'Month' },
            { key: 'total', header: 'Lost (units)', align: 'right', render: (r: LossRow) => formatNumber(r.total) },
            ...(['RM/PM shortage', 'No capacity', 'Data gap or not planned'] as const).map((header, i) => ({
              key: header,
              header: `${header} (units)`,
              align: 'right' as const,
              render: (r: LossRow) => formatNumber(r.segments[i]?.value),
            })),
          ]}
          rows={rows}
          rowKey={(r) => r.key}
        />
      }
    />
  );
}
