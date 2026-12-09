/*
 * Kind: component
 * Purpose: lists the Run_Control rows nobody has confirmed (an unconfirmed row is a number or setting still waiting for its owner to agree).
 * Used by: InputReport.
 */
import type { InspectResult } from '../api/types';
import { formatNumber } from '../lib/format';
import { XTable, type XColumn } from '../ui';

const asText = (v: unknown): string => (v === null || v === undefined ? '' : String(v));

export function InputUnconfirmed({ info }: { info: InspectResult }) {
  const rows = info.run_control?.unconfirmed ?? [];
  const columns: XColumn<{ parameter: string; value: unknown }>[] = [
    { key: 'parameter', header: 'Run_Control parameter' },
    { key: 'value', header: 'Value in the file', render: (r) => asText(r.value) },
  ];
  return (
    <>
      <p>
        {rows.length === 0
          ? 'Every Run_Control row is confirmed.'
          : `${formatNumber(rows.length)} of ${formatNumber(info.run_control?.rows)} Run_Control rows are not confirmed. Check each with the data owner before relying on a run.`}
      </p>
      <XTable caption="Unconfirmed Run_Control rows" columns={columns} rows={rows} rowKey={(r) => r.parameter} emptyText="Nothing is unconfirmed." />
    </>
  );
}
