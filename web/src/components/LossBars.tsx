/*
 * Kind: component
 * Purpose: horizontal bars of lost units, one row per month or cause, each row split into the three loss buckets (orange RM/PM, purple
 *          capacity, rose data gap). Bars are 24 px thick with a 2 px gap between segments, a rounded data end, a value at the tip,
 *          a hover tooltip, and a spoken summary on each row. Widths are values from the API over a round axis maximum.
 * Used by: LossByMonthChart, LossByCauseChart.
 */
import { useState, type PointerEvent } from 'react';
import { axisLabel, niceMax, ticksFor, widthPct } from '../lib/chartScale';
import { formatNumber } from '../lib/format';
import { LOSS_BUCKET_NAME, type LossBucket } from '../lib/labels';

export interface LossSegment {
  bucket: LossBucket;
  value: number | null;
}

export interface LossRow {
  key: string;
  label: string;
  segments: LossSegment[];
  /** The row's total as the API gives it; shown at the bar tip. */
  total: number | null;
}

interface Tip {
  x: number;
  y: number;
  row: LossRow;
}

export function LossBars({ rows, ariaLabel }: { rows: LossRow[]; ariaLabel: string }) {
  const [tip, setTip] = useState<Tip | null>(null);
  // The axis must hold the bar: a row's bar is its segments, so take the larger of the printed total and the segment sum.
  const max = niceMax(Math.max(0, ...rows.map((r) => Math.max(r.total ?? 0, r.segments.reduce((a, s) => a + (s.value ?? 0), 0)))));
  const ticks = ticksFor(max);

  const show = (e: PointerEvent<HTMLElement>, row: LossRow) => {
    const frame = e.currentTarget.closest('.lossbars')?.getBoundingClientRect();
    if (frame) setTip({ x: e.clientX - frame.left, y: e.clientY - frame.top, row });
  };

  return (
    <div className="lossbars" data-testid="loss-bars" role="group" aria-label={ariaLabel} onPointerLeave={() => setTip(null)}>
      <ul className="lossbars__rows">
        {rows.map((row) => {
          const visible = row.segments.filter((s) => widthPct(s.value, max) > 0);
          const spoken = `${row.label}: ${formatNumber(row.total)} units lost. ${row.segments.map((s) => `${LOSS_BUCKET_NAME[s.bucket]} ${formatNumber(s.value)}`).join('; ')}`;
          return (
            <li key={row.key} className="lossbars__row" aria-label={spoken} onPointerMove={(e) => show(e, row)}>
              <span className="lossbars__label">{row.label}</span>
              <span className="lossbars__track" aria-hidden="true">
                {ticks.map((t) => (
                  <span key={t} className="lossbars__grid" style={{ left: `${(t / max) * 100}%` }} />
                ))}
                <span className="lossbars__stack">
                  {visible.map((s, i) => (
                    <span
                      key={s.bucket}
                      className={`lossbars__seg lossbars__seg--${s.bucket}${i === visible.length - 1 ? ' lossbars__seg--end' : ''}`}
                      style={{ width: `${widthPct(s.value, max)}%` }}
                      data-bucket={s.bucket}
                    />
                  ))}
                </span>
              </span>
              <span className="lossbars__value" aria-hidden="true">
                {formatNumber(row.total)}
              </span>
            </li>
          );
        })}
      </ul>
      <div className="lossbars__axis" aria-hidden="true">
        <span />
        <span className="lossbars__ticks">
          {ticks.map((t) => (
            <span key={t} className="lossbars__tick" style={{ left: `${(t / max) * 100}%` }}>
              {axisLabel(t, max)}
            </span>
          ))}
        </span>
        <span />
      </div>
      {tip ? (
        <div className="lossbars__tip" role="presentation" style={{ left: tip.x, top: tip.y }} data-testid="loss-tip">
          <strong>{tip.row.label}</strong>
          <span className="lossbars__tipvalue">{formatNumber(tip.row.total)} units lost</span>
          {tip.row.segments.map((s) => (
            <span key={s.bucket} className="lossbars__tiprow">
              <span className={`lossbars__key lossbars__seg--${s.bucket}`} />
              {LOSS_BUCKET_NAME[s.bucket]}: {formatNumber(s.value)}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}
