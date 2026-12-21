// Tiny hash router: #/  #/people?...  #/p/<uid>?...  All filter state lives in the URL (shareable, back button works).
import { useEffect, useState } from 'react';

export interface Route {
  path: string;
  params: URLSearchParams;
}

/** The route as it is right now (read at call time, so deferred callbacks never act on a stale URL). */
export function currentRoute(): Route {
  const raw = window.location.hash.replace(/^#/, '') || '/';
  const [path, qs] = raw.split('?');
  return { path: path || '/', params: new URLSearchParams(qs || '') };
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(currentRoute);
  useEffect(() => {
    const on = () => setRoute(currentRoute());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return route;
}

export function href(path: string, params?: URLSearchParams): string {
  const qs = params ? params.toString() : '';
  return '#' + path + (qs ? '?' + qs : '');
}

export function go(path: string, params?: URLSearchParams) {
  window.location.hash = href(path, params);
}

/** Copy params with one key changed; changing any filter resets paging. */
export function withParam(params: URLSearchParams, key: string, value: string | number | null | undefined) {
  const p = new URLSearchParams(params);
  if (value === '' || value == null) p.delete(key);
  else p.set(key, String(value));
  if (key !== 'page') p.delete('page');
  return p;
}

/** The filters shared by every view: period, gender, country. */
export function globalParams(params: URLSearchParams): URLSearchParams {
  const p = new URLSearchParams();
  p.set('days', params.get('days') || '30');
  for (const k of ['gender', 'country']) {
    const v = params.get(k);
    if (v) p.set(k, v);
  }
  return p;
}
