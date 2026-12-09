/*
 * Kind: component
 * Purpose: the exact diff of a change set: sheet, cell, column, key, old value -> new value, source and reason, as the API gave it.
 * Used by: ChangesScreen.
 */
import type { DiffEntry } from '../api/types';
import { formatKey, formatRaw } from '../lib/format';
import { sourceLabel } from '../lib/labels';
import { XTable, type XColumn } from '../ui';

const columns: XColumn<DiffEntry>[] = [
  { key: 'sheet', header: 'Sheet' },
  { key: 'cell', header: 'Cell' },
  { key: 'column', header: 'Column' },
  { key: 'key', header: 'Row key', render: (d) => formatKey(d.key) },
  { key: 'old', header: 'Old value', render: (d) => <code>{formatRaw(d.old)}</code> },
  { key: 'arrow', header: '', render: () => <span aria-label="changes to">→</span> },
  { key: 'new', header: 'New value', render: (d) => <code>{formatRaw(d.new)}</code> },
  { key: 'source', header: 'Source', render: (d) => sourceLabel(d.source) },
  { key: 'yellow', header: 'Planner cell', render: (d) => (d.yellow === true ? 'Yellow' : d.yellow === false ? 'NOT yellow' : 'Not marked') },
  { key: 'reason', header: 'Reason' },
];

export function DiffTable({ diff }: { diff: DiffEntry[] }) {
  return <XTable caption="Exact changes (old value to new value)" columns={columns} rows={diff} rowKey={(d, i) => `${d.sheet}-${d.cell}-${i}`} emptyText="This change set has no changes." />;
}
