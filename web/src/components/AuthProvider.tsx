/*
 * Kind: component (context provider)
 * Purpose: loads the current user once, signs in and out, and sends the user back to the sign-in screen whenever any call answers 401.
 * Used by: App.
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { setUnauthorizedHandler, type ApiError } from '../api/client';
import { api } from '../api/endpoints';
import type { Me } from '../api/types';
import { AuthContext, type AuthState } from '../hooks/useAuth';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready'>('loading');

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    let cancelled = false;
    api.me().then((res) => {
      if (cancelled) return;
      setUser(res.data);
      setStatus('ready');
    });
    return () => {
      cancelled = true;
      setUnauthorizedHandler(null);
    };
  }, []);

  const login = useCallback(async (username: string, password: string): Promise<ApiError | null> => {
    const res = await api.login(username, password);
    if (res.data) setUser(res.data);
    return res.error;
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    setUser(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({ user, status, login, logout, can: (permission) => Boolean(user?.permissions.includes(permission)) }),
    [user, status, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
