/*
 * Kind: component
 * Purpose: chart 2 of 2. For one plan mode of a what-if: the fill rate of each month before the change (grey bar) and after it (black bar),
 *          on a fixed 0 to 100 axis, with a two-item legend, the value at each bar's tip and a "Show as table" switch. The two values
 *          per month come from the compare result (the Dashboard's own monthly fill rate for each run); nothing is calculated here.
 * Used by: WhatIfResult.
 */
import { useState } from 'react';
import type { CompareResult } from '../api/types';
import { formatPercent } from '../lib/format';
import { XButton, XTable } from '../ui';

export function BeforeAfterChart({ compare }: { compare: CompareResult }) {
  const [asTable, setAsTable] = useState(false);
  const [labelBefore, labelAfter] = compare.labels ?? ['before', 'after'];
  const months = compare.months_compared ?? [];
  const rows = months.map((m) => {
    const f = compare.by_month?.[m]?.fill_pct;
    return { month: m, before: f?.[labelBefore] ?? null, after: f?.[labelAfter] ?? null };
  });
  if (rows.length === 0 || rows.every((r) => r.before === null && r.after === null)) return null;
  const bar = (v: number | null) => `${Math.max(0, Math.min(100, v ?? 0))}%`;

  return (
    <div className="bachart" data-testid="before-after-chart">
      <div className="chart-head">
        <ul className="bachart__legend" aria-label="Legend">
          <li>
            <span className="bachart__key bachart__key--before" aria-hidden="true" /> Before the change
          </li>
          <li>
            <span className="bachart__key bachart__key--after" aria-hidden="true" /> After the change
          </li>
        </ul>
        <XButton variant="secondary" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? 'Show as chart' : 'Show as table'}
        </XButton>
      </div>
      {asTable ? (
        <XTable
          caption="Fill rate by month, before and after"
          hideCaption
          dense
          columns={[
            { key: 'month', header: 'Month' },
            { key: 'before', header: 'Before', align: 'right', render: (r) => formatPercent(r.before, 1) },
            { key: 'after', header: 'After', align: 'right', render: (r) => formatPercent(r.after, 1) },
          ]}
          rows={rows}
          rowKey={(r) => r.month}
        />
      ) : (
        <ul className="bachart__rows" role="group" aria-label="Fill rate by month, before and after">
          {rows.map((r) => (
            <li key={r.month} className="bachart__row" aria-label={`${r.month}: before ${formatPercent(r.before, 1)}, after ${formatPercent(r.after, 1)}`}>
              <span className="fillbars__label">{r.month}</span>
              <span className="bachart__bars" aria-hidden="true">
                <span className="bachart__line">
                  <span className="fillbars__track">
                    <span className="fillbars__bar bachart__bar--before" style={{ width: bar(r.before) }} />
                  </span>
                  <span className="fillbars__value">{formatPercent(r.before, 1)}</span>
                </span>
                <span className="bachart__line">
                  <span className="fillbars__track">
                    <span className="fillbars__bar bachart__bar--after" style={{ width: bar(r.after) }} />
                  </span>
                  <span className="fillbars__value">{formatPercent(r.after, 1)}</span>
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
