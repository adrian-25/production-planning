/*
 * Kind: component
 * Purpose: what is in the workbook: horizon, SKU counts, demand the solver will plan, BOM and component counts, and the policy values.
 * Used by: InputReport.
 */
import type { InspectResult } from '../api/types';
import { formatNumber } from '../lib/format';
import { KeyValueTable, type KeyValueRow } from './KeyValueTable';

const asText = (v: unknown): string => (v === null || v === undefined ? '' : String(v));

function counts(record: Record<string, number> | undefined): KeyValueRow[] {
  return Object.entries(record ?? {}).map(([label, value]) => ({ label, value: formatNumber(value), unit: 'count' }));
}

export function InputContents({ info }: { info: InspectResult }) {
  const demand = info.demand;
  const figures: KeyValueRow[] = [
    { label: 'Horizon', value: (info.horizon ?? []).join(', ') || '—' },
    { label: 'SKUs in SKU_Master', value: formatNumber(info.skus?.total), unit: 'SKUs' },
    { label: 'Demand rows matched to SKU_Master', value: `${formatNumber(demand?.rows_matched_to_sku_master)} of ${formatNumber(demand?.rows)}`, unit: 'rows' },
    { label: 'Demand the solver will plan (matched rows)', value: formatNumber(demand?.total_horizon_matched), unit: 'units' },
    { label: 'Demand on all rows', value: formatNumber(demand?.total_horizon_all_rows), unit: 'units' },
    { label: 'BOM lines', value: formatNumber(info.bom_lines), unit: 'lines' },
    { label: 'Components', value: formatNumber(info.components), unit: 'components' },
    { label: 'Input origin', value: asText(info.input_origin) || '—' },
  ];
  const policy = (record: Record<string, unknown> | undefined): KeyValueRow[] => Object.entries(record ?? {}).map(([label, v]) => ({ label, value: asText(v) }));
  return (
    <>
      {demand?.note ? <p>{demand.note}</p> : null}
      <KeyValueTable caption="Input workbook at a glance" rows={figures} />
      <KeyValueTable caption="SKUs by country" rows={counts(info.skus?.by_country)} labelHeader="Country" valueHeader="SKUs" hideUnit />
      <KeyValueTable caption="SKUs by category" rows={counts(info.skus?.by_category)} labelHeader="Category" valueHeader="SKUs" hideUnit />
      <KeyValueTable caption="Material flags (Material_Master)" rows={counts(info.material_flags)} labelHeader="Flag" valueHeader="Components" hideUnit />
      <KeyValueTable caption="Plan policy" rows={policy(info.plan_policy)} labelHeader="Parameter" valueHeader="Value" hideUnit />
      <KeyValueTable caption="Material policy" rows={policy(info.material_policy)} labelHeader="Parameter" valueHeader="Value" hideUnit />
    </>
  );
}
