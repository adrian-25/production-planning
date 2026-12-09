/*
 * Kind: helper
 * Purpose: the lever tiles of a run, in the Dashboard's order, from the API summary only. Nothing is added up or re-derived: a tile is a
 *          value the summary already holds, or the largest of several the summary holds (named in the tile's note). Levers the summary
 *          does not carry (BRAIDS lines at cap, months below minimum) are not shown rather than guessed.
 * Used by: KpiStrip.
 */
import type { RunSummary } from '../api/types';
import type { LossBucket } from './labels';
import { EMPTY, formatNumber, formatPercent } from './format';

export interface KpiTile {
  id: string;
  label: string;
  value: string;
  unit: string;
  /** Plain-language reading of the tile. */
  note?: string;
  bucket?: LossBucket;
}

/** True when the summary lists entries but none has a value: the figure is missing, which is not the same as "none needed". */
function allMissing(entries: Record<string, number | null>): boolean {
  const values = Object.values(entries);
  return values.length > 0 && values.every((v) => v === null);
}

function largest(entries: Record<string, number | null>): [string, number] | null {
  let best: [string, number] | null = null;
  for (const [k, v] of Object.entries(entries)) {
    if (v !== null && (best === null || v > best[1])) best = [k, v];
  }
  return best;
}

export function leverTiles(s: RunSummary): KpiTile[] {
  const tiles: KpiTile[] = [
    { id: 'fill', label: 'Fill rate', value: formatPercent(s.fill_pct), unit: 'of demand', note: 'How much of the forecast the plan can make' },
    { id: 'shortfall', label: 'Shortfall', value: formatNumber(s.shortfall_total), unit: 'units', note: 'Demand the plan cannot make' },
  ];
  if (s.lost_by_cause) {
    tiles.push(
      { id: 'rm_pm', label: 'Lost to RM/PM shortage', value: formatNumber(s.lost_by_cause.lost_rm_pm), unit: 'units', note: 'Raw or packing material missing', bucket: 'rm_pm' },
      { id: 'capacity', label: 'Lost to no capacity', value: formatNumber(s.lost_by_cause.lost_capacity), unit: 'units', note: 'Lines or people at their limit', bucket: 'capacity' },
      { id: 'data', label: 'Lost to data gap or not planned', value: formatNumber(s.lost_by_cause.lost_data_other), unit: 'units', note: 'Missing data, or not planned at any plant', bucket: 'data' },
    );
  }
  tiles.push({ id: 'overtime', label: 'Overtime', value: formatNumber(s.overtime_person_hours), unit: 'person-hours', note: 'Total used in the plan' });
  const mp = largest(s.additional_mp_peak);
  tiles.push({
    id: 'mp',
    label: 'Additional manpower',
    value: mp ? formatNumber(mp[1], 1) : allMissing(s.additional_mp_peak) ? EMPTY : 'None',
    unit: mp ? 'people at the busiest plant' : allMissing(s.additional_mp_peak) ? 'not available in this run' : 'extra people needed',
    note: mp ? `Peak month, ${mp[0]}` : undefined,
  });
  const zero = largest(s.skus_at_zero_days);
  tiles.push({
    id: 'zero',
    label: 'SKUs at zero days of cover',
    value: zero ? formatNumber(zero[1]) : allMissing(s.skus_at_zero_days) ? EMPTY : 'None',
    unit: zero ? 'SKUs in the worst month' : allMissing(s.skus_at_zero_days) ? 'not available in this run' : 'SKUs',
    note: zero ? zero[0] : undefined,
  });
  return tiles;
}
