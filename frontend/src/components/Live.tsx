// One visually hidden polite live region for the whole app. Views announce short status messages
// ("Loading…", "42 profiles", errors) instead of making the whole <main> a live region.
import { createContext, useContext, useEffect, useMemo, useState } from 'react';

const Ctx = createContext<(msg: string) => void>(() => {});

export function LiveRegionProvider({ children }: { children: React.ReactNode }) {
  const [msg, setMsg] = useState('');
  const announce = useMemo(() => (m: string) => setMsg(m), []);
  return (
    <Ctx.Provider value={announce}>
      {children}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">{msg}</div>
    </Ctx.Provider>
  );
}

/** Announce `msg` whenever it changes (null = say nothing new). */
export function useAnnounce(msg: string | null) {
  const announce = useContext(Ctx);
  useEffect(() => {
    if (msg != null) announce(msg);
  }, [msg, announce]);
}

/** Standard message for a fetch: loading, error, or a ready message. */
export function statusMessage(s: { loading: boolean; error: string | null }, ready: string | null): string | null {
  if (s.error) return 'Could not load data: ' + s.error;
  if (s.loading) return 'Loading…';
  return ready;
}
