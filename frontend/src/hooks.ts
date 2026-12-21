import { useEffect, useRef, useState } from 'react';
import { api } from './api';

/** Fetch JSON; while refetching, keep the previous data so the view holds its frame (rendered dimmed). */
export function useApi<T>(path: string | null, params?: URLSearchParams) {
  const key = path == null ? null : path + '?' + (params ? params.toString() : '');
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean; key: string | null }>(
    { data: null, error: null, loading: path != null, key: null });
  useEffect(() => {
    if (key == null || path == null) return;
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    api<T>(path, params)
      .then((data) => alive && setState({ data, error: null, loading: false, key }))
      .catch((e: unknown) => alive && setState((s) => ({ ...s, error: String((e as Error).message || e), loading: false })));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

/** Width of an element, kept current with ResizeObserver. */
export function useWidth<E extends HTMLElement>(): [React.RefObject<E | null>, number] {
  const ref = useRef<E>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setW(Math.floor(entry.contentRect.width)));
    ro.observe(el);
    setW(Math.floor(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}
