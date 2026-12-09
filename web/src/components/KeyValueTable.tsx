/*
 * Kind: component
 * Purpose: a "name, value, unit" table for summary figures (plan mode, totals, policy values).
 * Used by: RunKpis, InputReport.
 */
import type { LossBucket } from '../lib/labels';
import { XTable, type XColumn } from '../ui';
import { LossBucketTag } from './LossBucketTag';

export interface KeyValueRow {
  label: string;
  value: string;
  unit?: string;
  /** Colours the label as a loss bucket. */
  bucket?: LossBucket | null;
}

export interface KeyValueTableProps {
  caption: string;
  rows: KeyValueRow[];
  labelHeader?: string;
  valueHeader?: string;
  /** Hide the unit column (for tables without units, such as policy settings). */
  hideUnit?: boolean;
}

export function KeyValueTable({ caption, rows, labelHeader = 'Measure', valueHeader = 'Value', hideUnit = false }: KeyValueTableProps) {
  const columns: XColumn<KeyValueRow>[] = [
    { key: 'label', header: labelHeader, render: (r) => (r.bucket ? <LossBucketTag bucket={r.bucket}>{r.label}</LossBucketTag> : r.label) },
    { key: 'value', header: valueHeader, align: hideUnit ? 'left' : 'right' },
  ];
  if (!hideUnit) columns.push({ key: 'unit', header: 'Unit', render: (r) => r.unit ?? '' });
  return <XTable caption={caption} columns={columns} rows={rows} rowKey={(r) => r.label} dense />;
}
