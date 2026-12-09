/*
 * Kind: component (routing)
 * Purpose: decides what the user sees: a spinner while the session is checked, the sign-in screen when nobody is signed in
 *          (also after any 401), otherwise the app shell with its screens.
 * Used by: App.
 */
import { Navigate, Route, Routes } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { ApprovalsScreen } from '../screens/ApprovalsScreen';
import { AuditScreen } from '../screens/AuditScreen';
import { ChangesScreen } from '../screens/ChangesScreen';
import { CompareScreen } from '../screens/CompareScreen';
import { InputsScreen } from '../screens/InputsScreen';
import { NotFoundScreen } from '../screens/NotFoundScreen';
import { RunDetailScreen } from '../screens/RunDetailScreen';
import { RunStepScreen } from '../screens/RunStepScreen';
import { RunsScreen } from '../screens/RunsScreen';
import { SignInScreen } from '../screens/SignInScreen';
import { WhatIfScreen } from '../screens/WhatIfScreen';
import { XSpinner } from '../ui';
import { AppShell } from './AppShell';

export function AppRoutes() {
  const { user, status } = useAuth();
  if (status === 'loading') return <XSpinner label="Checking your session…" />;
  if (!user) return <SignInScreen />;
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Navigate to="/inputs" replace />} />
        <Route path="/inputs" element={<InputsScreen />} />
        <Route path="/start" element={<RunStepScreen />} />
        <Route path="/runs" element={<RunsScreen />} />
        <Route path="/run" element={<RunDetailScreen />} />
        <Route path="/compare" element={<CompareScreen />} />
        <Route path="/whatif" element={<WhatIfScreen />} />
        <Route path="/changes" element={<ChangesScreen />} />
        <Route path="/approvals" element={<ApprovalsScreen />} />
        <Route path="/audit" element={<AuditScreen />} />
        <Route path="*" element={<NotFoundScreen />} />
      </Route>
    </Routes>
  );
}
