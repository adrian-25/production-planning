/*
 * Kind: component
 * Purpose: shows a spinner while a query loads, a plain error message with a retry button when it fails, and the content when it works.
 *          No screen is ever blank while it waits.
 * Used by: every screen.
 */
import type { ReactNode } from 'react';
import type { QueryState } from '../hooks/useQuery';
import { XButton, XSpinner } from '../ui';

export interface QueryBoundaryProps<T> {
  query: QueryState<T>;
  loadingLabel?: string;
  children: (data: T) => ReactNode;
}

export function QueryBoundary<T>({ query, loadingLabel, children }: QueryBoundaryProps<T>) {
  if (query.loading) return <XSpinner label={loadingLabel} />;
  if (query.error && query.data === null) {
    return (
      <div className="inline-error" role="alert">
        <p>{query.error.message}</p>
        <XButton variant="secondary" onClick={() => void query.reload()}>
          Try again
        </XButton>
      </div>
    );
  }
  if (query.data === null) return null;
  return <>{children(query.data)}</>;
}
