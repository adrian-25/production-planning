/*
 * Kind: screen
 * Purpose: Sign in with a username and password. A wrong password always gets the same generic message; too many attempts gets the
 *          API's own message. The session is a cookie set by the API; nothing is stored in the browser.
 * Used by: App (shown whenever nobody is signed in).
 */
import { useEffect, useState } from 'react';
import { useAuth } from '../hooks/useAuth';
import { SplitLogin } from '../components/SplitLogin';

export const GENERIC_SIGN_IN_ERROR = 'Sign-in failed. Check your username and password and try again.';

export function SignInScreen() {
  const { login } = useAuth();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.title = 'Sign in - Production Planning';
  }, []);

  const submit = async () => {
    setBusy(true);
    setError(null);
    const failure = await login(username.trim(), password);
    setBusy(false);
    if (failure) {
      setError(failure.status === 401 ? GENERIC_SIGN_IN_ERROR : failure.message);
      setPassword('');
    }
  };

  return (
    <>
      <SplitLogin
        username={username}
        password={password}
        onUsernameChange={setUsername}
        onPasswordChange={setPassword}
        onSubmit={() => void submit()}
        error={error}
        submitting={busy}
      />
      <footer className="footer">Prototype</footer>
    </>
  );
}
