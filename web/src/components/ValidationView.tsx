/*
 * Kind: component
 * Purpose: the result of checking an input workbook: counts of errors, warnings and notes, and each finding in a table.
 * Used by: InputReport, UploadForm.
 */
import type { Finding, ValidateResult } from '../api/types';
import { formatNumber } from '../lib/format';
import { severityLabel, severityTone } from '../lib/labels';
import { XBadge, XTable, type XColumn } from '../ui';

const columns: XColumn<Finding>[] = [
  { key: 'id', header: 'Check' },
  { key: 'severity', header: 'Level', render: (f) => <XBadge tone={severityTone(f.severity)}>{severityLabel(f.severity)}</XBadge> },
  { key: 'sheet', header: 'Sheet' },
  { key: 'message', header: 'What was found' },
  {
    key: 'where',
    header: 'Where',
    render: (f) => (f.where.length ? `${f.where.slice(0, 3).join('; ')}${f.count > 3 ? ` (and ${formatNumber(f.count - 3)} more)` : ''}` : ''),
  },
];

export function ValidationView({ result }: { result: ValidateResult }) {
  const { ERROR, WARN, INFO } = result.counts;
  return (
    <div data-testid="validation-view">
      <p className="badge-row">
        {result.ok ? <XBadge tone="success">No errors: this input can be used</XBadge> : <XBadge tone="danger">Has errors: fix before running</XBadge>}
        <XBadge tone={ERROR > 0 ? 'danger' : 'neutral'}>{`${formatNumber(ERROR)} errors`}</XBadge>
        <XBadge tone={WARN > 0 ? 'warning' : 'neutral'}>{`${formatNumber(WARN)} warnings`}</XBadge>
        <XBadge>{`${formatNumber(INFO)} notes`}</XBadge>
      </p>
      <XTable caption="Findings" columns={columns} rows={result.findings} rowKey={(f, i) => `${f.id}-${f.sheet}-${i}`} emptyText="No findings." />
    </div>
  );
}
