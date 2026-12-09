/*
 * Kind: component
 * Purpose: a table-shaped sheet from a run workbook: client-side paging (25 rows a page), a column picker built from the columns the
 *          API returned, a note when the API capped the rows, and the loss-bucket colours on a "Bucket" column (Loss_Explainer).
 * Used by: SheetViewer.
 */
import { useState } from 'react';
import type { SheetTable } from '../api/types';
import { formatCell, formatNumber } from '../lib/format';
import { bucketOfText } from '../lib/labels';
import { XInput, XTable, type XColumn } from '../ui';
import { LossBucketTag, LossLegend } from './LossBucketTag';
import { Pager } from './Pager';

export const TABLE_PAGE_SIZE = 25;

export function SheetTableView({ result }: { result: SheetTable }) {
  const [page, setPage] = useState(1);
  const [hidden, setHidden] = useState<string[]>([]);
  const visible = result.columns.filter((c) => !hidden.includes(c));
  const pages = Math.max(1, Math.ceil(result.rows.length / TABLE_PAGE_SIZE));
  const current = Math.min(page, pages);
  const rows = result.rows.slice((current - 1) * TABLE_PAGE_SIZE, current * TABLE_PAGE_SIZE);
  const columns: XColumn<Record<string, unknown>>[] = visible.map((c) => ({
    key: c,
    header: c,
    render: (r) => {
      const bucket = c === 'Bucket' ? bucketOfText(r[c]) : null;
      return bucket ? <LossBucketTag bucket={bucket}>{formatCell(c, r[c])}</LossBucketTag> : formatCell(c, r[c]);
    },
  }));
  const hasBuckets = visible.includes('Bucket') && result.rows.some((r) => bucketOfText(r.Bucket) !== null);

  const toggle = (c: string, show: boolean) => setHidden((h) => (show ? h.filter((x) => x !== c) : [...h, c]));

  return (
    <>
      <details className="column-picker">
        <summary>Columns ({visible.length} of {result.columns.length} shown)</summary>
        <div className="column-picker__list">
          {result.columns.map((c) => (
            <XInput key={c} type="checkbox" label={c} checked={!hidden.includes(c)} onChange={(e) => toggle(c, e.target.checked)} />
          ))}
        </div>
      </details>
      <p data-testid="sheet-counts">
        {formatNumber(result.matched)} rows in the sheet; {formatNumber(result.rows.length)} loaded.
        {result.truncated ? ' The API returns at most 500 rows per request, so the rest cannot be paged here: download the workbook for the full sheet.' : ''}
      </p>
      {hasBuckets ? <LossLegend /> : null}
      <XTable caption="Sheet rows" hideCaption dense columns={columns} rows={rows} rowKey={(r, i) => `${String(r.row ?? i)}-${i}`} emptyText="This sheet has no rows." />
      <Pager page={current} pages={pages} onPage={setPage} />
    </>
  );
}
