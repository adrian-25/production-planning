/*
 * Kind: helper
 * Purpose: axis scale for the loss charts: a round maximum and evenly spaced ticks. Scale only; no figure shown to the planner is changed here.
 * Used by: LossByMonthChart, LossByCauseChart.
 */

/** Smallest "nice" number (1, 2, 4, 5 times a power of ten) that is at least `value`; 1 when there is nothing to plot. */
export function niceMax(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 1;
  const power = Math.pow(10, Math.floor(Math.log10(value)));
  const step = [1, 2, 4, 5, 10].find((s) => s * power >= value) ?? 10;
  return step * power;
}

/** Three tick values: 0, half, and `max` (halves of 1, 2, 4, 5 times a power of ten are clean numbers). */
export function ticksFor(max: number): number[] {
  return [0, max / 2, max];
}

/** Axis label: whole numbers under 10,000, compact (10K, 1.5M) above, one style per axis. */
export function axisLabel(value: number, max: number): string {
  if (max < 10) return Number(value.toFixed(1)).toLocaleString('en-US');       // tiny axes: 0, 0.5, 1 (not 0, 1, 1)
  if (max < 10_000) return Math.round(value).toLocaleString('en-US');
  if (max < 1_000_000) return `${Math.round(value / 1_000)}K`;
  return `${Number((value / 1_000_000).toFixed(1))}M`;
}

/** Width of a bar segment as a percentage of the axis, never negative. */
export function widthPct(value: number | null | undefined, max: number): number {
  if (value === null || value === undefined || !(value > 0)) return 0;
  return Math.min(100, (value / max) * 100);
}
