import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import type { ApiResult } from '../api/client';
import { XToastProvider } from '../ui';
import { useAppData } from './useAppData';
import { useAuth } from './useAuth';
import { useQuery, type QueryOptions } from './useQuery';
import { useSessionFlag } from './useSessionFlag';

const wrapper = ({ children }: { children: ReactNode }) => <XToastProvider>{children}</XToastProvider>;
const ok = <T,>(data: T): ApiResult<T> => ({ data, error: null });
const fail = (message: string, status = 500): ApiResult<string> => ({ data: null, error: { status, message } });

describe('useQuery', () => {
  it('loads data and reports loading first', async () => {
    const fetcher = vi.fn(async () => ok('hello'));
    const { result } = renderHook(() => useQuery('k', fetcher), { wrapper });
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe('hello'));
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it('shows a specific error toast and keeps the error', async () => {
    const { result } = renderHook(() => useQuery('k', async () => fail('Server said no')), { wrapper: ({ children }) => <XToastProvider>{children}<span>.</span></XToastProvider> });
    await waitFor(() => expect(result.current.error?.message).toBe('Server said no'));
    expect(result.current.data).toBeNull();
  });

  it('shows the toast text on screen', async () => {
    function Probe() {
      useQuery('k', async () => fail('Specific API message'));
      return null;
    }
    render(<XToastProvider><Probe /></XToastProvider>);
    expect(await screen.findByRole('alert')).toHaveTextContent('Specific API message');
  });

  it('does not toast when silent', async () => {
    function Probe() {
      useQuery('k', async () => fail('hidden'), { silent: true });
      return null;
    }
    render(<XToastProvider><Probe /></XToastProvider>);
    await act(async () => {});
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('does nothing while the key is null and clears when it becomes null', async () => {
    const fetcher = vi.fn(async () => ok('x'));
    const { result, rerender } = renderHook(({ k }: { k: string | null }) => useQuery(k, fetcher), { wrapper, initialProps: { k: null as string | null } });
    expect(result.current.loading).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
    rerender({ k: 'a' });
    await waitFor(() => expect(result.current.data).toBe('x'));
    rerender({ k: null });
    await waitFor(() => expect(result.current.data).toBeNull());
  });

  it('clears old data when the key changes so numbers never show under the wrong name', async () => {
    let n = 0;
    const fetcher = vi.fn(async () => ok(`value ${++n}`));
    const { result, rerender } = renderHook(({ k }: { k: string }) => useQuery(k, fetcher), { wrapper, initialProps: { k: 'a' } });
    await waitFor(() => expect(result.current.data).toBe('value 1'));
    rerender({ k: 'b' });
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe('value 2'));
  });

  it('reload keeps what is on screen if the second call fails', async () => {
    const answers: ApiResult<string>[] = [ok('first'), fail('later failure')];
    const fetcher = vi.fn(async () => answers.shift() as ApiResult<string>);
    const { result } = renderHook(() => useQuery('k', fetcher, { silent: true }), { wrapper });
    await waitFor(() => expect(result.current.data).toBe('first'));
    await act(async () => {
      await result.current.reload();
    });
    expect(result.current.data).toBe('first');
    expect(result.current.error?.message).toBe('later failure');
  });

  it('ignores an answer that arrives after a newer request', async () => {
    const resolvers: ((r: ApiResult<string>) => void)[] = [];
    const fetcher = vi.fn(() => new Promise<ApiResult<string>>((resolve) => resolvers.push(resolve)));
    const { result } = renderHook(() => useQuery('k', fetcher, { silent: true }), { wrapper });
    await waitFor(() => expect(resolvers).toHaveLength(1));
    let second: Promise<void> = Promise.resolve();
    act(() => {
      second = result.current.reload();
    });
    await waitFor(() => expect(resolvers).toHaveLength(2));
    await act(async () => {
      resolvers[1]?.(ok('new'));
      await second;
    });
    await act(async () => {
      resolvers[0]?.(ok('old'));
    });
    expect(result.current.data).toBe('new');
  });

  it('polls on the interval and toasts a poll failure only once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const fetcher = vi.fn<() => Promise<ApiResult<string>>>();
      fetcher.mockResolvedValueOnce(ok('a')).mockResolvedValue(fail('poll failed'));
      function Probe({ options }: { options: QueryOptions }) {
        useQuery('k', fetcher, options);
        return null;
      }
      render(<XToastProvider><Probe options={{ refetchMs: 1000 }} /></XToastProvider>);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3500);
      });
      expect(fetcher.mock.calls.length).toBeGreaterThanOrEqual(4);
      expect(screen.getAllByRole('alert')).toHaveLength(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('useSessionFlag', () => {
  it('remembers the value in sessionStorage only', () => {
    const { result } = renderHook(() => useSessionFlag('flag.test', false));
    expect(result.current[0]).toBe(false);
    act(() => result.current[1](true));
    expect(window.sessionStorage.getItem('flag.test')).toBe('1');
    const again = renderHook(() => useSessionFlag('flag.test', false));
    expect(again.result.current[0]).toBe(true);
    act(() => again.result.current[1](false));
    expect(window.sessionStorage.getItem('flag.test')).toBe('0');
  });

  it('still works when storage is unavailable', () => {
    const get = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    const set = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    const { result } = renderHook(() => useSessionFlag('x', true));
    expect(result.current[0]).toBe(true);
    act(() => result.current[1](false));
    expect(result.current[0]).toBe(false);
    get.mockRestore();
    set.mockRestore();
  });
});

describe('context hooks outside their provider', () => {
  it('fail loudly', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    expect(() => renderHook(() => useAuth())).toThrow(/AuthProvider/);
    expect(() => renderHook(() => useAppData())).toThrow(/AppDataProvider/);
    spy.mockRestore();
  });
});
