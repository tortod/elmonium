// Typed client for the Python JSON API (elm_tracker/web.py).

export type Gender = 'M' | 'F';

export interface Meta {
  countries: { name: string; n: number }[];
  first: string | null;
  last: string | null;
  ok_runs: number;
  tz: string;
  paused: boolean;
  interval_minutes: number;
  /** The signed-in admin user. */
  user?: string;
  /** False until the owner has entered the Elmonium address (ELM_SITE_URL) in the setup wizard. */
  site_configured?: boolean;
}

export interface Point {
  t: string;
  M: number;
  F: number;
  total: number;
}

export interface Overview {
  kpi: {
    online_now: number | null;
    online_now_at: string | null;
    avg_online: number | null;
    peak: number | null;
    peak_at: string | null;
    tracked: number;
    interval_min: number;
  };
  series: Point[];
  heatmap: (number | null)[][];
  health: Record<string, number>;
  last_run: { started_at: string; status: string; error: string | null } | null;
}

export interface PersonRow {
  uid: number;
  name: string;
  age: number | null;
  gender: Gender | null;
  seeking: Gender | null;
  city: string;
  country: string;
  sessions: number;
  total_min: number;
  avg_min: number;
  last_seen: string;
  top_hours: number[];
}

export interface People {
  total: number;
  page: number;
  page_size: number;
  rows: PersonRow[];
}

export interface Session {
  start: string;
  end: string;
  snapshots: number;
  est_min: number;
}

export interface ProfileData {
  profile: {
    uid: number;
    name: string;
    age: number | null;
    gender: Gender | null;
    seeking: Gender | null;
    city: string;
    country: string;
    first_seen: string;
    last_seen: string;
    /** Link to the profile on Elmonium; null when the Elmonium address is not configured. */
    url: string | null;
  };
  kpi: {
    sessions: number;
    total_min: number;
    avg_min: number | null;
    longest_min: number;
    days_seen: number;
    top_hours: number[];
  };
  heatmap: (number | null)[][];
  heatmap_seen: number[][];
  heatmap_total: number[][];
  sessions: Session[];
  interval_min: number;
}

// ---------------------------------------------------------------- transport

/** Header the server requires on every POST (simple CSRF guard: cross-site forms cannot set it). */
const CSRF_HEADER = { 'X-Requested-With': 'elmonium' } as const;

/** Fired on window whenever a data endpoint answers 401; App listens and switches to the sign-in view. */
export const UNAUTHORIZED_EVENT = 'elmonium:unauthorized';

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfter: number | null;
  constructor(status: number, message: string, retryAfter: number | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

/** Turn a non-OK response into an ApiError, using the server's {"error": "..."} text when there is one. */
async function toError(r: Response): Promise<ApiError> {
  let message = `${r.status} ${r.statusText}`.trim();
  let retryAfter: number | null = null;
  try {
    const text = await r.text();
    try {
      const body = JSON.parse(text) as { error?: unknown; retry_after?: unknown };
      if (typeof body.error === 'string' && body.error) message = body.error;
      if (typeof body.retry_after === 'number') retryAfter = body.retry_after;
    } catch {
      if (text) message = `${r.status} ${text.slice(0, 200)}`;
    }
  } catch {
    /* body unreadable: keep the status line */
  }
  return new ApiError(r.status, message, retryAfter);
}

function signalUnauthorized() {
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

export async function api<T>(path: string, params?: URLSearchParams): Promise<T> {
  const qs = params && params.toString() ? '?' + params.toString() : '';
  const r = await fetch('/api/' + path + qs, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
  if (!r.ok) {
    if (r.status === 401) signalUnauthorized();
    throw await toError(r);
  }
  return (await r.json()) as T;
}

async function post(path: string, body?: unknown): Promise<Response> {
  return fetch('/api/' + path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { ...CSRF_HEADER, 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(body ?? {}),
  });
}

// ---------------------------------------------------------------- auth

export interface Me {
  user: string;
}

/** Sign in. Resolves with the user name; rejects with ApiError (401 wrong password, 429 locked out, 503 not set up). */
export async function login(username: string, password: string, remember: boolean): Promise<Me> {
  const r = await post('login', { username, password, remember });
  if (!r.ok) throw await toError(r);
  return (await r.json()) as Me;
}

export async function logout(): Promise<void> {
  const r = await post('logout');
  if (!r.ok && r.status !== 401) throw await toError(r);
}

/** The signed-in user, or null when not signed in. Rejects on other errors (e.g. 503 admin login not configured). */
export async function me(): Promise<Me | null> {
  const r = await fetch('/api/me', { credentials: 'same-origin', headers: { Accept: 'application/json' } });
  if (r.status === 401) return null;
  if (!r.ok) throw await toError(r);
  return (await r.json()) as Me;
}
