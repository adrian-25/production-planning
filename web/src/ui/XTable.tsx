/*
 * Kind: UI adapter component (mimics shared-ui XTable)
 * Purpose: the only place a <table> is written. Black header row with white text, a caption for screen readers,
 *          horizontal scroll on narrow screens (the scroll area is keyboard reachable) and an empty state.
 * Used by: every screen that shows rows.
 */
import type { ReactNode } from 'react';

export interface XColumn<T> {
  key: string;
  header: ReactNode;
  render?: (row: T, index: number) => ReactNode;
  align?: 'left' | 'right';
}

export interface XTableProps<T> {
  columns: XColumn<T>[];
  rows: T[];
  rowKey: (row: T, index: number) => string;
  /** Accessible name of the table. Shown above it unless hideCaption is set. */
  caption: string;
  hideCaption?: boolean;
  emptyText?: string;
  dense?: boolean;
}

export function XTable<T>({ columns, rows, rowKey, caption, hideCaption = false, emptyText = 'Nothing to show.', dense = false }: XTableProps<T>) {
  return (
    // A scrollable region must be reachable by keyboard so wide tables can be scrolled without a mouse (WCAG 2.1.1).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="x-table-scroll" role="region" aria-label={`${caption} (scrollable)`} tabIndex={0}>
      <table className={`x-table${dense ? ' x-table--dense' : ''}`}>
        <caption className={hideCaption ? 'visually-hidden' : 'x-table__caption'}>{caption}</caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={c.align === 'right' ? 'x-table__right' : undefined}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="x-table__empty">
                {emptyText}
              </td>
            </tr>
          ) : (
            rows.map((row, i) => (
              <tr key={rowKey(row, i)}>
                {columns.map((c) => (
                  <td key={c.key} className={c.align === 'right' ? 'x-table__right' : undefined}>
                    {c.render ? c.render(row, i) : String((row as Record<string, unknown>)[c.key] ?? '')}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
