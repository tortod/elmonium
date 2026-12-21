// Sessions on a 24-hour axis, one row per calendar day (tracker timezone). Sessions crossing midnight are split at
// the real local midnight (DST days are 23 or 25 hours long). Keyboard: one tab stop per timeline (roving tabindex);
// left/right arrows, Home and End move between bars and the tooltip follows focus.
import { useRef, useState } from 'react';
import { fmtDayKey, pad2, tzParts } from '../format';
import { useWidth } from '../hooks';
import { cssVar, useTheme } from '../theme';
import { pointOf, useTooltip } from './Tooltip';

export interface TimelineSession {
  start: string;
  est_min: number;
}

interface Props<S extends TimelineSession> {
  sessions: S[];
  maxDays: number;
  colorVar: string;
  describe: (s: S) => { head: string; value: string; name?: string };
}

interface Seg<S> { day: string; a: number; b: number; s: S }

/** Local minute-of-day including seconds (tz offsets are whole minutes, so UTC seconds = local seconds). */
const minuteOf = (t: number) => tzParts(new Date(t)).min + (((t % 60e3) + 60e3) % 60e3) / 60e3;

/** First instant after `t` that is local midnight in the tracker timezone. */
function nextLocalMidnight(t: number): number {
  const day = tzParts(new Date(t)).key;
  let m = Math.floor(t / 60e3) * 60e3 + (1440 - tzParts(new Date(t)).min) * 60e3;  // right on a 24 h day
  for (let i = 0; i < 4; i++) {
    const q = tzParts(new Date(m));
    if (q.key !== day && q.min === 0) break;
    if (q.key === day) m += (1440 - q.min) * 60e3;  // 25 h day (DST ends): still the same day
    else m -= q.min * 60e3;                         // 23 h day (DST starts): overshot into the next day
  }
  return m > t ? m : t + 60e3;
}

export function Timeline<S extends TimelineSession>({ sessions, maxDays, colorVar, describe }: Props<S>) {
  useTheme();
  const [ref, width] = useWidth<HTMLDivElement>();
  const tip = useTooltip();
  const svgRef = useRef<SVGSVGElement>(null);
  const [active, setActive] = useState(0);

  const segs: Seg<S>[] = [];
  for (const s of sessions) {
    const end = new Date(s.start).getTime() + s.est_min * 60e3;
    let cur = new Date(s.start).getTime();
    while (cur < end) {
      const day = tzParts(new Date(cur)).key;
      const midnight = nextLocalMidnight(cur);
      const segEnd = Math.min(end, midnight);
      const a = minuteOf(cur);
      const b = segEnd === midnight ? 1440 : Math.max(a, minuteOf(segEnd));
      segs.push({ day, a, b: Math.min(1440, b), s });
      cur = segEnd;
    }
  }
  const days = [...new Set(segs.map((x) => x.day))].sort().slice(-maxDays);
  if (!days.length) return <div ref={ref} className="chart"><div className="empty">No sessions in this period.</div></div>;

  // Measured width (320 only until the first measurement); narrow screens get short day labels and a smaller margin.
  const W = width ? Math.max(260, width) : 320;
  const narrow = W < 420;
  const m = { l: narrow ? 50 : 92, r: 8, t: 18 }, rh = 22;
  const iw = W - m.l - m.r, H = m.t + days.length * rh + 4;
  const X = (min: number) => m.l + (min / 1440) * iw;
  const row = new Map(days.map((d, i) => [d, i]));
  const color = cssVar(colorVar);
  const hourStep = iw / 8 >= 22 ? 3 : 6;
  const bars = segs.filter((g) => row.has(g.day))
    .sort((x, y) => (row.get(x.day) as number) - (row.get(y.day) as number) || x.a - y.a);
  const act = Math.min(active, bars.length - 1);

  const onKeyDown = (e: React.KeyboardEvent<SVGSVGElement>) => {
    let k = act;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') k -= 1;
    else if (e.key === 'ArrowRight' || e.key === 'ArrowDown') k += 1;
    else if (e.key === 'Home') k = 0;
    else if (e.key === 'End') k = bars.length - 1;
    else return;
    e.preventDefault();
    k = Math.max(0, Math.min(bars.length - 1, k));
    setActive(k);
    svgRef.current?.querySelector<SVGRectElement>(`[data-bar="${k}"]`)?.focus();
  };

  return (
    <div ref={ref} className="chart">
      <svg ref={svgRef} width={W} height={H} role="group" aria-label="Sessions per day: use arrow keys to move between sessions" onKeyDown={onKeyDown}>
        {Array.from({ length: 24 / hourStep + 1 }, (_, i) => i * hourStep).map((h) => {
          const x = Math.round(X(h * 60)) + 0.5;
          return (
            <g key={h} aria-hidden="true">
              <line x1={x} x2={x} y1={m.t - 4} y2={H} className="grid-line" />
              {h < 24 && <text x={x + 3} y={12}>{pad2(h)}</text>}
            </g>
          );
        })}
        {days.map((d, i) => (
          <text key={d} x={0} y={m.t + i * rh + rh / 2 + 4} aria-hidden="true">{fmtDayKey(d, narrow)}</text>
        ))}
        {bars.map((g, k) => {
          const t = describe(g.s);
          const x = X(g.a);
          return (
            <rect key={k} className="bar" tabIndex={k === act ? 0 : -1} rx={4} fill={color} data-bar={k}
              x={x} y={m.t + (row.get(g.day) as number) * rh + 5} width={Math.max(4, X(g.b) - x)} height={rh - 10}
              aria-label={`${t.head}: ${t.value}`}
              onPointerMove={(e) => tip.show(pointOf(e), t.head, [{ value: t.value, name: t.name }])}
              onPointerLeave={(e) => { if (e.pointerType === 'mouse') tip.hide(); }}
              onFocus={(e) => { setActive(k); tip.show(pointOf(e.currentTarget), t.head, [{ value: t.value, name: t.name }]); }}
              onBlur={tip.hide} />
          );
        })}
      </svg>
    </div>
  );
}
