/*
 * Kind: test helper
 * Purpose: render the whole app (or one component with the app's providers) against the mocked API.
 * Used by: all component and screen tests.
 */
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { App } from '../App';
import type { Me } from '../api/types';
import { AppDataProvider } from '../components/AppDataProvider';
import { AuthProvider } from '../components/AuthProvider';
import { XToastProvider } from '../ui';
import { INPUTS, POLICY } from './fixtures';
import { mockApi, type Handler, type MockApi } from './mockApi';

export function baseRoutes(me: Me | null): Record<string, Handler> {
  return {
    'GET /auth/me': me ? { json: me } : { status: 401, json: { detail: 'Not signed in' } },
    'GET /policy': { json: POLICY },
    'GET /approvals': { json: [] },
    'GET /jobs': { json: [] },
    'GET /inputs': { json: INPUTS },
    'POST /auth/logout': { json: { ok: true } },
  };
}

export interface Rendered {
  api: MockApi;
  user: ReturnType<typeof userEvent.setup>;
}

/** The whole app at a path, signed in as `me` (null = nobody signed in). */
export function renderApp(path: string, me: Me | null, extra: Record<string, Handler> = {}): Rendered {
  const api = mockApi({ ...baseRoutes(me), ...extra });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
  return { api, user };
}

/** One component inside the same providers the app uses (toasts, sign-in state, shared data). */
export function renderWithProviders(ui: ReactElement, me: Me | null, extra: Record<string, Handler> = {}): Rendered {
  const api = mockApi({ ...baseRoutes(me), ...extra });
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <XToastProvider>
        <AuthProvider>
          <AppDataProvider>{ui}</AppDataProvider>
        </AuthProvider>
      </XToastProvider>
    </MemoryRouter>,
  );
  return { api, user };
}
