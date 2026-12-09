/*
 * Kind: component
 * Purpose: the split sign-in layout used by GCPL apps: black brand panel (name, one sentence, three things you get) beside the form.
 *          Presentation only; SignInScreen owns the state and calls the API. No SSO button: there is no Entra registration yet.
 *          The single h1 of the page is "Sign in", so the page title is the same as before the redesign.
 * Used by: SignInScreen.
 */
import type { FormEvent } from 'react';
import { XButton, XInput } from '../ui';

export interface SplitLoginProps {
  username: string;
  password: string;
  onUsernameChange: (value: string) => void;
  onPasswordChange: (value: string) => void;
  onSubmit: () => void;
  error: string | null;
  submitting: boolean;
}

const HIGHLIGHTS = [
  'Every number comes from the solver, never from the assistant.',
  'Every change is approved by a second person.',
  'Every step is written to an audit log.',
];

export function SplitLogin({ username, password, onUsernameChange, onPasswordChange, onSubmit, error, submitting }: SplitLoginProps) {
  const handle = (e: FormEvent) => {
    e.preventDefault();
    onSubmit();
  };
  return (
    <div className="login-page">
      <div className="login-page__brand">
        <div className="login-page__brand-top">
          <img className="login-page__logo" src="/gcpl-logo-white.png" alt="Godrej Consumer Products" width={990} height={125} />
          <p className="login-page__eyebrow">GCPL · Internal tool · Prototype</p>
        </div>
        <div className="login-page__brand-body">
          <p className="login-page__title">Production Planning</p>
          <p className="login-page__subtitle">Ask about the plan, try a what-if, and see before against after.</p>
          <ul className="login-page__highlights">
            {HIGHLIGHTS.map((h) => (
              <li key={h}>{h}</li>
            ))}
          </ul>
        </div>
        <p className="login-page__brand-footer">Godrej Consumer Products Limited</p>
      </div>
      <main className="login-page__form-panel">
        <div className="login-page__form-card">
          <h1 className="login-page__form-title">Sign in</h1>
          <p className="login-page__form-subtitle">Use your account to continue.</p>
          <form onSubmit={handle} aria-label="Sign in" className="login-page__stack">
            <XInput label="Username" autoComplete="username" required value={username} onChange={(e) => onUsernameChange(e.target.value)} />
            <XInput label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => onPasswordChange(e.target.value)} />
            {error ? (
              <p className="inline-error" role="alert" data-testid="signin-error">
                {error}
              </p>
            ) : null}
            <XButton type="submit" loading={submitting} data-testid="signin-submit">
              Sign in
            </XButton>
          </form>
          <p className="login-page__hint">Prototype: local accounts only, synthetic and November reference data.</p>
        </div>
      </main>
    </div>
  );
}
