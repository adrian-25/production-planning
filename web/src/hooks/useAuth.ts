/*
 * Kind: hook + context
 * Purpose: who is signed in (from the API session cookie, never from browser storage), their role and permissions.
 * Used by: AuthProvider (supplies it), App, AppShell, every screen that shows or hides a role-based button.
 */
import { createContext, useContext } from 'react';
import type { ApiError } from '../api/client';
import type { Me } from '../api/types';

export interface AuthState {
  user: Me | null;
  /** "loading" until the first /auth/me answer arrives. */
  status: 'loading' | 'ready';
  login: (username: string, password: string) => Promise<ApiError | null>;
  logout: () => Promise<void>;
  /** True when the signed-in user's role has this permission (the API stays the real guard). */
  can: (permission: string) => boolean;
}

export const AuthContext = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
