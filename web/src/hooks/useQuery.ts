/*
 * Kind: hook
 * Purpose: load data from the API with a loading state, a specific error toast, a reload function and optional polling.
 *          Pass key = null to hold off. A new key clears the old data so one run's numbers never show under another's name.
 * Used by: all screens and the app data provider.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { ApiError, ApiResult } from '../api/client';
import { useToast } from '../ui';

export interface QueryState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  /** Fetch again without clearing what is on screen. */
  reload: () => Promise<void>;
}

export interface QueryOptions {
  /** Poll every this many milliseconds. null or undefined = no polling. */
  refetchMs?: number | null;
  /** Do not toast errors (the caller shows them in the page). */
  silent?: boolean;
}

export function useQuery<T>(key: string | null, fetcher: () => Promise<ApiResult<T>>, options: QueryOptions = {}): QueryState<T> {
  const toast = useToast();
  const { refetchMs = null, silent = false } = options;
  const fetcherRef = useRef(fetcher);
  useLayoutEffect(() => {
    fetcherRef.current = fetcher;
  });
  const seq = useRef(0);
  const hadError = useRef(false);
  const [state, setState] = useState<{ data: T | null; error: ApiError | null; loading: boolean }>({ data: null, error: null, loading: key !== null });

  const run = useCallback(
    async (mode: 'initial' | 'reload' | 'poll') => {
      const mine = ++seq.current;
      if (mode === 'initial') setState({ data: null, error: null, loading: true });
      const res = await fetcherRef.current();
      if (mine !== seq.current) return; // a newer request or an unmount made this answer stale
      setState((prev) => ({ data: res.data ?? (res.error ? prev.data : null), error: res.error, loading: false }));
      if (res.error && !silent && !(mode === 'poll' && hadError.current)) toast.error(res.error.message);
      hadError.current = res.error !== null;
    },
    [silent, toast],
  );

  useEffect(() => {
    if (key === null) {
      setState({ data: null, error: null, loading: false });
      return undefined;
    }
    hadError.current = false;
    void run('initial');
    return () => {
      seq.current += 1;
    };
  }, [key, run]);

  useEffect(() => {
    if (key === null || !refetchMs) return undefined;
    const id = window.setInterval(() => void run('poll'), refetchMs);
    return () => window.clearInterval(id);
  }, [key, refetchMs, run]);

  const reload = useCallback(() => run('reload'), [run]);
  return { ...state, reload };
}
