import { useCallback, useEffect, useRef, useState } from 'react';
import { logout, me, UNAUTHORIZED_EVENT, type Meta } from './api';
import { ErrorBoundary } from './components/ErrorBoundary';
import { LiveRegionProvider, useAnnounce } from './components/Live';
import { TooltipProvider } from './components/Tooltip';
import { ErrorBox, Status } from './components/ui';
import { setTimeZone } from './format';
import { useApi } from './hooks';
import { globalParams, go, useRoute } from './router';
import { ThemeContext, useThemeState } from './theme';
import { Data } from './views/Data';
import { Login } from './views/Login';
import { OverviewView } from './views/Overview';
import { PeopleView } from './views/People';
import { ProfileView } from './views/Profile';

type Auth =
  | { kind: 'checking' }
  | { kind: 'in'; user: string; fresh: boolean }
  | { kind: 'out'; notice: string | null }
  | { kind: 'error'; message: string };

export function App() {
  const { theme, toggle } = useThemeState();
  const [auth, setAuth] = useState<Auth>({ kind: 'checking' });
  // Where to go after signing in: the route the user asked for (or was on when the session ended).
  const returnTo = useRef<string>(window.location.hash || '#/');
  const [said, setSaid] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    me()
      .then((m) => alive && setAuth(m ? { kind: 'in', user: m.user, fresh: false } : { kind: 'out', notice: null }))
      .catch((e: unknown) => alive && setAuth({ kind: 'error', message: String((e as Error).message || e) }));
    return () => { alive = false; };
  }, []);

  // Any data endpoint answering 401 (session expired, password changed, server restarted with a new key) -> sign-in view.
  useEffect(() => {
    const on = () => setAuth((a) => {
      if (a.kind !== 'in') return a;
      returnTo.current = window.location.hash || '#/';
      return { kind: 'out', notice: 'Your session has ended. Please sign in again.' };
    });
    window.addEventListener(UNAUTHORIZED_EVENT, on);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, on);
  }, []);

  const onSignedIn = useCallback((user: string) => {
    const target = returnTo.current || '#/';
    if (window.location.hash !== target) window.location.hash = target;
    setSaid('Signed in as ' + user);
    setAuth({ kind: 'in', user, fresh: true });
  }, []);

  const onSignOut = useCallback(async () => {
    try {
      await logout();
    } catch {
      /* the cookie is gone or the server is unreachable; either way show the sign-in view */
    }
    returnTo.current = '#/';
    setSaid('Signed out');
    setAuth({ kind: 'out', notice: 'You have signed out.' });
  }, []);

  const themeBtn = (
    <button className="icon-btn" type="button" onClick={toggle} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`}>
      {theme === 'dark' ? '☀' : '☾'}
    </button>
  );

  return (
    <ThemeContext.Provider value={theme}>
      <LiveRegionProvider>
        <Announcer msg={said} />
        {auth.kind === 'in' ? (
          <Dashboard user={auth.user} focusOnMount={auth.fresh} onSignOut={onSignOut} themeBtn={themeBtn} />
        ) : (
          <>
            <header className="topbar">
              <Brand />
              <div className="spacer" />
              {themeBtn}
            </header>
            <main>
              <ErrorBoundary resetKey={auth.kind}>
                {auth.kind === 'checking' && <div className="empty">Loading…</div>}
                {auth.kind === 'error' && <ErrorBox message={auth.message} />}
                {auth.kind === 'out' && <Login onSignedIn={onSignedIn} notice={auth.notice} />}
              </ErrorBoundary>
            </main>
          </>
        )}
      </LiveRegionProvider>
    </ThemeContext.Provider>
  );
}

function Brand() {
  return <div className="brand"><span className="brand-dot" aria-hidden="true" />Elmonium</div>;
}

function Dashboard({ user, focusOnMount, onSignOut, themeBtn }: {
  user: string;
  focusOnMount: boolean;
  onSignOut: () => void;
  themeBtn: React.ReactNode;
}) {
  const { path, params } = useRoute();
  const meta = useApi<Meta>('meta');
  const [q, setQ] = useState('');
  if (meta.data) setTimeZone(meta.data.tz);
  const mainRef = useRef<HTMLElement>(null);
  const prevPath = useRef(path);

  // Right after signing in, the focused login form is gone: put focus at the start of the content.
  useEffect(() => {
    if (!focusOnMount) return;
    const main = mainRef.current;
    if (!main) return;
    if (!main.hasAttribute('tabindex')) main.setAttribute('tabindex', '-1');
    main.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // On a view change (not a filter change), start at the top and move focus to the new view's heading,
  // so keyboard and screen-reader users land on the new content. preventScroll avoids a smooth-scroll jump.
  useEffect(() => {
    if (prevPath.current === path) return;
    prevPath.current = path;
    window.scrollTo(0, 0);
    const main = mainRef.current;
    if (!main) return;
    const target = main.querySelector<HTMLElement>('h1') ?? main;
    if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
    target.focus({ preventScroll: true });
  }, [path]);

  const profile = path.match(/^\/p\/(\d+)$/);
  const onPeople = path.startsWith('/people') || !!profile;
  const onData = path === '/data';

  let body: React.ReactNode;
  if (meta.error) body = <ErrorBox message={meta.error} />;
  else if (!meta.data) body = <div className="empty">Loading…</div>;
  else if (profile) body = <ProfileView key={path} uid={profile[1]} params={params} />;
  else if (path.startsWith('/people')) body = <PeopleView params={params} meta={meta.data} />;
  else if (onData) body = <Data />;
  else body = <OverviewView params={params} meta={meta.data} />;

  const gp = globalParams(params).toString();
  return (
    <>
      <Announcer msg={meta.error ? 'Could not load data: ' + meta.error : null} />
      <TooltipProvider resetKey={path + '?' + params.toString()}>
        <header className="topbar">
          <Brand />
          <nav className="nav" aria-label="Main">
            <a href={'#/?' + gp} className={!onPeople && !onData ? 'active' : ''} aria-current={!onPeople && !onData ? 'page' : undefined}>Overview</a>
            <a href={'#/people?' + gp} className={onPeople ? 'active' : ''} aria-current={onPeople ? 'page' : undefined}>People</a>
            <a href={'#/data?' + gp} className={onData ? 'active' : ''} aria-current={onData ? 'page' : undefined}>Data</a>
          </nav>
          <div className="spacer" />
          <form className="quick-search" role="search" onSubmit={(e) => {
            e.preventDefault();
            const p = globalParams(params);
            if (q.trim()) p.set('q', q.trim());
            go('/people', p);
          }}>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" strokeWidth="2.2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
            <input type="search" placeholder="Search name, city or id…" aria-label="Search profiles" value={q} onChange={(e) => setQ(e.target.value)} />
          </form>
          <div className="account">
            <span className="account-user" title={'Signed in as ' + user}>
              <span className="sr-only">Signed in as </span>{user}
            </span>
            <button className="icon-btn" type="button" onClick={onSignOut}>Sign out</button>
          </div>
          {themeBtn}
        </header>
        <main ref={mainRef}>
          {meta.data?.paused && (
            <div className="banner" role="status">
              <Status kind="warning">Collection is paused</Status>
              <span className="muted">No new snapshots are being taken. To resume, run <code>sudo elmctl resume</code> on the Lenovo.</span>
            </div>
          )}
          {meta.data && meta.data.site_configured === false && (
            <div className="banner" role="status">
              <Status kind="warning">The Elmonium address is not set</Status>
              <span className="muted">The collector cannot run yet. On the Lenovo run <code>sudo bash deploy/setup.sh</code> in <code>~/elmonium</code>.</span>
            </div>
          )}
          <ErrorBoundary resetKey={path + '?' + params.toString()}>{body}</ErrorBoundary>
        </main>
      </TooltipProvider>
    </>
  );
}

function Announcer({ msg }: { msg: string | null }) {
  useAnnounce(msg);
  return null;
}
