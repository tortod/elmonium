// Formatting helpers. All times are shown in the tracker's configured timezone (ELM_TIMEZONE), not the browser's,
// so the hours on charts match the hours stored in the database.

let TZ = 'Europe/Sofia';
export const setTimeZone = (tz: string) => { TZ = tz || TZ; };
export const timeZone = () => TZ;

const fmt = (opts: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-GB', { timeZone: TZ, ...opts });

export const fmtFull = (d: Date) =>
  fmt({ weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(d);
export const fmtTime = (d: Date) => fmt({ hour: '2-digit', minute: '2-digit' }).format(d);
export const fmtDay = (d: Date) => fmt({ weekday: 'short', day: 'numeric', month: 'short' }).format(d);

export function fmtAxis(d: Date, spanMs: number): string {
  if (spanMs <= 2 * 86400e3) return fmt({ hour: '2-digit', minute: '2-digit' }).format(d);
  if (spanMs <= 365 * 86400e3) return fmt({ day: 'numeric', month: 'short' }).format(d);
  return fmt({ month: 'short', year: 'numeric' }).format(d);
}

/** Axis ticks on round local boundaries: whole hours (1-12 h steps) or local midnights (1-180 day steps).
 *  Each tick is re-snapped in the tracker timezone, so DST changes inside the range never shift the labels
 *  off round hours / midnights; ticks that snapping pushed outside [t0, t1] are dropped. */
export function axisTicks(t0: number, t1: number, maxTicks: number): number[] {
  const H = 3600e3, D = 86400e3, span = t1 - t0;
  const start = Math.floor(t0 / 60e3) * 60e3;
  const ticks: number[] = [];
  const push = (t: number, unitMin: number) => {
    const into = tzParts(new Date(t)).min % unitMin;  // re-snap after DST changes
    const s = into === 0 ? t : t + (into > unitMin / 2 ? unitMin - into : -into) * 60e3;
    if (s >= t0 && s <= t1 && (!ticks.length || s > ticks[ticks.length - 1])) ticks.push(s);
  };
  if (span <= 2 * D) {
    const step = [1, 2, 3, 6, 12].find((s) => span / (s * H) <= maxTicks) ?? 24;
    const unit = step * 60;
    const into = tzParts(new Date(start)).min % unit;
    for (let t = start + ((unit - into) % unit) * 60e3; t <= t1 + H; t += step * H) push(t, unit);
  } else {
    const step = [1, 2, 3, 7, 14, 30, 60, 90].find((s) => span / (s * D) <= maxTicks) ?? 180;
    const toMidnight = (1440 - tzParts(new Date(start)).min) % 1440;
    for (let t = start + toMidnight * 60e3; t <= t1 + H; t += step * D) push(t, 1440);
  }
  return ticks;
}

export const fmtNum = (v: number | null | undefined) => (v == null ? '–' : Math.round(v).toLocaleString('en-US'));

export function fmtDur(min: number | null | undefined): string {
  if (min == null) return '–';
  const m = Math.round(min);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return `${h} h${r ? ' ' + String(r).padStart(2, '0') + ' min' : ''}`;
}

export function fmtAgo(iso: string | null | undefined): string {
  if (!iso) return '–';
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** Most frequent hours, shown in clock order (e.g. 04:00, 05:00, 06:00). */
export const fmtHours = (hs: number[] | undefined) =>
  hs && hs.length ? [...hs].sort((a, b) => a - b).map((h) => String(h).padStart(2, '0') + ':00').join(', ') : '–';

/** Calendar day key (YYYY-MM-DD) and minute-of-day of a date, in the tracker timezone. */
export function tzParts(d: Date): { key: string; min: number } {
  const p: Record<string, string> = {};
  fmt({ year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(d)
    .forEach((x) => { p[x.type] = x.value; });
  return { key: `${p.year}-${p.month}-${p.day}`, min: Number(p.hour) * 60 + Number(p.minute) };
}

/** Label for a calendar-day key (YYYY-MM-DD) built from its own parts, so no timezone can shift it a day. */
export function fmtDayKey(key: string, short?: boolean): string {
  const [y, m, d] = key.split('-').map(Number);
  const opts: Intl.DateTimeFormatOptions = short ? { day: 'numeric', month: 'short' } : { weekday: 'short', day: 'numeric', month: 'short' };
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...opts }).format(new Date(Date.UTC(y, m - 1, d, 12)));
}

export const pad2 = (n: number) => String(n).padStart(2, '0');
