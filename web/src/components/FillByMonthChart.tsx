/*
 * Kind: component
 * Purpose: chart 1 of 2. One thin horizontal bar per month showing the fill rate the Dashboard's "Fill rate %" row gives for that month,
 *          on a fixed 0 to 100 axis. One series in greyscale, so no legend; the value is printed at the bar's tip, each row is read out to
 *          screen readers, and "Show as table" swaps the bars for the same numbers. Nothing is calculated here.
 * Used by: RunKpis.
 */
import { useState } from 'react';
import type { RunSummary } from '../api/types';
import { formatPercent } from '../lib/format';
import { XButton, XCard, XTable } from '../ui';

const TICKS = [0, 50, 100];

export function FillByMonthChart({ summary }: { summary: RunSummary }) {
  const [asTable, setAsTable] = useState(false);
  const rows = summary.horizon.map((m) => ({ month: m, fill: summary.by_month[m]?.fill_pct ?? null }));
  if (rows.every((r) => r.fill === null)) return null;

  return (
    <XCard title="Fill rate by month" level={3}>
      <div className="chart-head">
        <p className="chart-head__note">Share of each month's forecast the plan can make. Higher is better.</p>
        <XButton variant="secondary" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable} data-testid="fill-chart-toggle">
          {asTable ? 'Show as chart' : 'Show as table'}
        </XButton>
      </div>
      {asTable ? (
        <XTable
          caption="Fill rate by month"
          hideCaption
          columns={[
            { key: 'month', header: 'Month' },
            { key: 'fill', header: 'Fill rate', align: 'right', render: (r) => formatPercent(r.fill, 1) },
          ]}
          rows={rows}
          rowKey={(r) => r.month}
        />
      ) : (
        <div className="fillbars" role="group" aria-label="Fill rate by month" data-testid="fill-chart">
          <ul className="fillbars__rows">
            {rows.map((r) => (
              <li key={r.month} className="fillbars__row" aria-label={`${r.month}: fill rate ${formatPercent(r.fill, 1)}`} title={`${r.month}: ${formatPercent(r.fill, 1)}`}>
                <span className="fillbars__label">{r.month}</span>
                <span className="fillbars__track" aria-hidden="true">
                  {TICKS.map((t) => (
                    <span key={t} className="fillbars__grid" style={{ left: `${t}%` }} />
                  ))}
                  <span className="fillbars__bar" style={{ width: `${Math.max(0, Math.min(100, r.fill ?? 0))}%` }} data-testid="fill-bar" />
                </span>
                <span className="fillbars__value" aria-hidden="true">
                  {formatPercent(r.fill, 1)}
                </span>
              </li>
            ))}
          </ul>
          <div className="fillbars__axis" aria-hidden="true">
            <span />
            <span className="fillbars__ticks">
              {TICKS.map((t) => (
                <span key={t} className="fillbars__tick" style={{ left: `${t}%` }}>
                  {t}%
                </span>
              ))}
            </span>
            <span />
          </div>
        </div>
      )}
    </XCard>
  );
}
