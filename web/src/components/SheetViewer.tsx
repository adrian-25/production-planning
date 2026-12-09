/*
 * Kind: component
 * Purpose: read any common sheet of a full run's output workbook through POST /runs/sheet. A sheet picker, a column picker built from
 *          the columns the API returns, and a paged table. Material sheets always show the material banner above the table.
 *          The sheet and one filter live in the address (?sheet=&fcol=&fval=&fop=) so the assistant can open a filtered view for the user;
 *          an active filter is shown above the table with a Clear button.
 * Used by: RunDetailScreen.
 */
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/endpoints';
import type { SheetRaw, SheetResult } from '../api/types';
import { useQuery } from '../hooks/useQuery';
import { formatCell } from '../lib/format';
import { isMaterialSheet } from '../lib/labels';
import { XButton, XSelect, XTable, type XColumn } from '../ui';
import { MaterialBanner } from './MaterialBanner';
import { Pager } from './Pager';
import { QueryBoundary } from './QueryBoundary';
import { SheetTableView } from './SheetTableView';

export const COMMON_SHEETS = ['Dashboard', 'Executive_Summary', 'Loss_Explainer', 'Material_Bottlenecks', 'Component_Traceability', 'Line_Utilisation', 'Cover_Bands', 'FG_Production_Plan'];
export const RAW_WINDOW = 50;
const TABLE_FETCH_LIMIT = 500;

function letterOrder(a: string, b: string): number {
  return a.length - b.length || a.localeCompare(b);
}

function rawColumns(result: SheetRaw): string[] {
  return [...new Set(result.rows.flatMap((r) => Object.keys(r.cells)))].sort(letterOrder);
}

export function SheetViewer({ run }: { run: string }) {
  const [params, setParams] = useSearchParams();
  const fromUrl = params.get('sheet');
  const sheet = fromUrl && COMMON_SHEETS.includes(fromUrl) ? fromUrl : (COMMON_SHEETS[0] ?? 'Dashboard');
  const fcol = params.get('fcol');
  const fval = params.get('fval');
  const fop = params.get('fop') === 'contains' ? 'contains' : 'eq';
  const filters = fcol && fval ? [{ column: fcol, op: fop, value: fval }] : undefined;
  const [rawPage, setRawPage] = useState(1);
  const from = (rawPage - 1) * RAW_WINDOW + 1;

  const query = useQuery<SheetResult>(`sheet:${run}:${sheet}:${rawPage}:${fcol ?? ''}:${fop}:${fval ?? ''}`, () =>
    api.runSheet({ run, sheet, filters, limit: TABLE_FETCH_LIMIT, row_from: from, row_to: from + RAW_WINDOW - 1 }),
  );

  const pick = (value: string) => {
    setParams({ run, sheet: value }, { replace: true });
    setRawPage(1);
  };
  const clearFilter = () => setParams({ run, sheet }, { replace: true });

  return (
    <div data-testid="sheet-viewer">
      <XSelect label="Sheet" value={sheet} onChange={(e) => pick(e.target.value)} options={COMMON_SHEETS.map((s) => ({ value: s, label: s }))} />
      {filters ? (
        <p className="badge-row" data-testid="sheet-filter">
          Filtered: {fcol} {fop === 'contains' ? 'contains' : '='} {fval}
          <XButton variant="secondary" onClick={clearFilter} data-testid="sheet-filter-clear">
            Clear filter
          </XButton>
        </p>
      ) : null}
      {isMaterialSheet(sheet) ? <MaterialBanner text={query.data?.banner} /> : null}
      <QueryBoundary query={query} loadingLabel="Loading the sheet…">
        {(result) => {
          if (result.kind === 'table') return <SheetTableView key={`${run}-${sheet}`} result={result} />;
          const letters = rawColumns(result);
          const columns: XColumn<SheetRaw['rows'][number]>[] = [
            { key: 'row', header: 'Row', align: 'right', render: (r) => String(r.row) },
            ...letters.map((l) => ({ key: l, header: l, render: (r: SheetRaw['rows'][number]) => formatCell('', r.cells[l]) })),
          ];
          return (
            <>
              {result.banner && !isMaterialSheet(sheet) ? <MaterialBanner text={result.banner} /> : null}
              <p>Showing rows {result.row_range[0]} to {result.row_range[1]} of the sheet as laid out in the workbook.</p>
              <XTable caption="Sheet cells" hideCaption dense columns={columns} rows={result.rows} rowKey={(r) => String(r.row)} emptyText="No cells in this range." />
              <Pager page={rawPage} hasNext={result.rows.length > 0} onPage={setRawPage} />
            </>
          );
        }}
      </QueryBoundary>
    </div>
  );
}
