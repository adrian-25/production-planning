/*
 * Kind: component
 * Purpose: Previous / Next buttons with "Page x of y" (or just "Page x" when the total is not known).
 * Used by: SheetViewer.
 */
import { XButton } from '../ui';

export interface PagerProps {
  page: number;
  /** Total pages when known. */
  pages?: number;
  /** Used when the total is not known. */
  hasNext?: boolean;
  onPage: (page: number) => void;
}

export function Pager({ page, pages, hasNext = false, onPage }: PagerProps) {
  const canNext = pages === undefined ? hasNext : page < pages;
  return (
    <nav className="pager" aria-label="Pages">
      <XButton variant="secondary" onClick={() => onPage(page - 1)} disabled={page <= 1}>
        Previous
      </XButton>
      <span aria-live="polite">{pages === undefined ? `Page ${page}` : `Page ${page} of ${pages}`}</span>
      <XButton variant="secondary" onClick={() => onPage(page + 1)} disabled={!canNext}>
        Next
      </XButton>
    </nav>
  );
}
