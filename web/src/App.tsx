/*
 * Kind: component (application root)
 * Purpose: wires the providers (toasts, sign-in state) around the routes. The router itself is supplied by main.tsx (or by a test).
 * Used by: main.tsx.
 */
import { AppRoutes } from './components/AppRoutes';
import { AuthProvider } from './components/AuthProvider';
import { XToastProvider } from './ui';

export function App() {
  return (
    <XToastProvider>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </XToastProvider>
  );
}
