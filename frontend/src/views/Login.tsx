// Sign-in card. Shown by App whenever the server says "login required"; on success App returns to the remembered route.
import { useState } from 'react';
import { ApiError, login } from '../api';
import { useAnnounce } from '../components/Live';
import './Login.css';

function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 429 && e.retryAfter != null && !/minute/i.test(e.message)) {
      const min = Math.max(1, Math.ceil(e.retryAfter / 60));
      return `Too many attempts. Try again in ${min} minute${min === 1 ? '' : 's'}.`;
    }
    return e.message;
  }
  return 'Could not reach the dashboard. Check the connection and try again.';
}

export function Login({ onSignedIn, notice }: { onSignedIn: (user: string) => void; notice?: string | null }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [remember, setRemember] = useState(false);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useAnnounce(busy ? 'Signing in…' : null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!username.trim() || !password) {
      setError('Enter your username and password.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const r = await login(username.trim(), password, remember);
      setPassword('');
      onSignedIn(r.user);
    } catch (err) {
      setPassword('');
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <form className="card login-card" onSubmit={submit} noValidate aria-labelledby="login-title" aria-busy={busy}>
        <div className="login-brand" aria-hidden="true"><span className="brand-dot" /></div>
        <h1 id="login-title">Sign in to Elmonium</h1>
        {notice && !error && <p className="login-notice" role="status">{notice}</p>}
        <label className="login-field">
          <span>Username</span>
          <input
            type="text" name="username" autoComplete="username" autoCapitalize="none" autoCorrect="off"
            spellCheck={false} autoFocus required value={username} disabled={busy}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label className="login-field">
          <span>Password</span>
          <span className="pw-row">
            <input
              type={show ? 'text' : 'password'} name="password" autoComplete="current-password" required
              value={password} disabled={busy} aria-describedby={error ? 'login-error' : undefined}
              aria-invalid={error ? true : undefined} onChange={(e) => setPassword(e.target.value)}
            />
            <button
              type="button" className="pw-toggle" onClick={() => setShow(!show)} aria-pressed={show}
              aria-label={show ? 'Hide password' : 'Show password'}
            >
              {show ? 'Hide' : 'Show'}
            </button>
          </span>
        </label>
        <label className="login-check">
          <input type="checkbox" checked={remember} disabled={busy} onChange={(e) => setRemember(e.target.checked)} />
          <span>Keep me signed in for 30 days</span>
        </label>
        {error && <p id="login-error" className="login-error" role="alert">{error}</p>}
        <button type="submit" className="login-submit" disabled={busy}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
        <p className="login-help muted">
          Forgot the password? On the Lenovo run <code>sudo elmctl admin-password</code>.
        </p>
      </form>
    </div>
  );
}
