// Multi-series time line. Crosshair snaps to the nearest snapshot; one tooltip lists every series.
// Arrow keys move the crosshair when the plot has focus. End labels are dropped when they would collide.
import { useEffect, useMemo, useRef, useState } from 'react';
import { axisTicks, fmtNum } from '../format';
import { useWidth } from '../hooks';
import { cssVar, useTheme } from '../theme';
import { pointOf, useTooltip } from './Tooltip';

export interface Series<P> {
  key: keyof P & string;
  name: string;
  colorVar: string;
}

interface Props<P extends { t: string }> {
  points: P[];
  series: Series<P>[];
  fmtAxis: (d: Date, spanMs: number) => string;
  fmtFull: (d: Date) => string;
  height?: number;
  label: string;
}

function niceMax(v: number): number {
  if (!v || v <= 0) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/** Average consecutive points so there are at most ~1 per 2px (keeps narrow screens readable). */
function fitToWidth<P extends { t: string }>(points: P[], keys: (keyof P & string)[], maxPoints: number): P[] {
  if (points.length <= maxPoints || maxPoints < 2) return points;
  const size = Math.ceil(points.length / maxPoints);
  const out: P[] = [];
  for (let i = 0; i < points.length; i += size) {
    const chunk = points.slice(i, i + size);
    const p = { ...chunk[Math.floor(chunk.length / 2)] } as Record<string, unknown>;
    for (const k of keys) p[k] = chunk.reduce((a, c) => a + Number(c[k] ?? 0), 0) / chunk.length;
    out.push(p as P);
  }
  return out;
}

export function LineChart<P extends { t: string }>({ points: raw, series, fmtAxis, fmtFull, height = 260, label }: Props<P>) {
  useTheme();
  const [ref, width] = useWidth<HTMLDivElement>();
  const tip = useTooltip();
  const [idx, setIdx] = useState<number | null>(null);
  const pointerFocus = useRef(false);
  const val = (p: P, k: keyof P) => Number(p[k] ?? 0);
  const seriesKey = series.map((s) => s.key + ':' + s.name + ':' + s.colorVar).join('|');

  // Measured width (320 only until the first measurement); never below 260 so labels stay legible.
  const W0 = width ? Math.max(260, width) : 320;
  const narrow = W0 < 480;
  // On narrow screens the end labels show only the number (the legend names the series), so the right margin shrinks.
  const m = useMemo(() => (narrow ? { l: 38, r: 50, t: 10, b: 28 } : { l: 44, r: 92, t: 10, b: 28 }), [narrow]);
  const points = useMemo(() => fitToWidth(raw, series.map((s) => s.key), Math.floor((W0 - m.l - m.r) / 2)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [raw, seriesKey, W0, m]);
  // Re-bucketing (resize, new data) invalidates the crosshair index.
  const tipShown = useRef(false);
  useEffect(() => {
    setIdx(null);
    if (tipShown.current) { tipShown.current = false; tip.hide(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [points]);
  const geo = useMemo(() => {
    const W = W0, H = height;
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const times = points.map((p) => new Date(p.t).getTime());
    const t0 = times[0] ?? 0;
    const t1 = times.length && times[times.length - 1] !== t0 ? times[times.length - 1] : t0 + 1;
    const ymax = niceMax(Math.max(1, ...points.flatMap((p) => series.map((s) => val(p, s.key)))));
    const X = (t: number) => m.l + ((t - t0) / (t1 - t0)) * iw;
    const Y = (v: number) => m.t + ih - (v / ymax) * ih;
    return { W, H, iw, ih, times, t0, t1, ymax, X, Y };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [points, seriesKey, W0, height, m]);

  if (!points.length) return <div ref={ref} className="chart"><div className="empty">No snapshots in this period yet.</div></div>;
  const { W, H, iw, ih, times, t0, t1, ymax, X, Y } = geo;
  const cur = idx == null ? null : Math.max(0, Math.min(points.length - 1, idx));  // clamp: points may have just changed
  const surface = cssVar('--surface-1');
  const span = t1 - t0, nt = Math.max(2, Math.floor(iw / 110));

  const nearest = (t: number) => {
    let lo = 0, hi = times.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (times[mid] < t) lo = mid; else hi = mid; }
    return t - times[lo] < times[hi] - t ? lo : hi;
  };
  const showAt = (i: number, pos: { x: number; y: number }) => {
    const j = Math.max(0, Math.min(points.length - 1, i));
    setIdx(j);
    tipShown.current = true;
    tip.show(pos, fmtFull(new Date(times[j])), series.map((s) => ({ value: fmtNum(val(points[j], s.key)), name: s.name, color: cssVar(s.colorVar) })));
  };
  const hide = () => { setIdx(null); tipShown.current = false; tip.hide(); };
  const showAtPointer = (e: React.PointerEvent<SVGRectElement>) => {
    const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    showAt(nearest(t0 + ((e.clientX - r.left - m.l) / iw) * (t1 - t0)), pointOf(e));
  };

  const last = points[points.length - 1];
  const ends = series.map((s) => ({ s, v: val(last, s.key), y: Y(val(last, s.key)) })).sort((a, b) => a.y - b.y);
  const collide = ends.some((e, i) => i > 0 && e.y - ends[i - 1].y < 15);

  return (
    <div ref={ref} className="chart">
      {series.length > 1 && (
        <div className="legend">
          {series.map((s) => (
            <span className="key" key={s.key}><span className="line-key" style={{ background: cssVar(s.colorVar) }} />{s.name}</span>
          ))}
        </div>
      )}
      <svg width={W} height={H} role="group" aria-label={label}>
        {[0, 1, 2, 3, 4].map((i) => {
          const v = (ymax * i) / 4, y = Math.round(Y(v)) + 0.5;
          return (
            <g key={i}>
              <line x1={m.l} x2={m.l + iw} y1={y} y2={y} className={i === 0 ? 'axis-line' : 'grid-line'} />
              <text x={m.l - 8} y={y + 4} textAnchor="end">{fmtNum(v)}</text>
            </g>
          );
        })}
        {axisTicks(t0, t1, nt).map((t) => {
          const x = X(t);
          const anchor = x - m.l < 24 ? 'start' : m.l + iw - x < 24 ? 'end' : 'middle';
          return (
            <g key={t}>
              <line x1={Math.round(x) + 0.5} x2={Math.round(x) + 0.5} y1={m.t + ih} y2={m.t + ih + 4} className="axis-line" />
              <text x={x} y={H - 8} textAnchor={anchor}>{fmtAxis(new Date(t), span)}</text>
            </g>
          );
        })}
        {series.map((s) => (
          <path key={s.key} className="series" fill="none" stroke={cssVar(s.colorVar)} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
            d={points.map((p, i) => (i ? 'L' : 'M') + X(times[i]).toFixed(1) + ',' + Y(val(p, s.key)).toFixed(1)).join('')} />
        ))}
        {ends.map((e) => (
          <g key={e.s.key}>
            <circle cx={m.l + iw} cy={e.y} r={4} fill={cssVar(e.s.colorVar)} stroke={surface} strokeWidth={2} />
            {!collide && <text className="end-label" x={m.l + iw + 10} y={e.y + 4}>{(series.length > 1 && !narrow ? e.s.name + ' ' : '') + fmtNum(e.v)}</text>}
          </g>
        ))}
        {cur != null && (
          <g pointerEvents="none">
            <line className="crosshair" x1={X(times[cur])} x2={X(times[cur])} y1={m.t} y2={m.t + ih} />
            {series.map((s) => (
              <circle key={s.key} cx={X(times[cur])} cy={Y(val(points[cur], s.key))} r={4} fill={cssVar(s.colorVar)} stroke={surface} strokeWidth={2} />
            ))}
          </g>
        )}
        <rect x={m.l} y={m.t} width={iw} height={ih} className="hit" tabIndex={0} aria-label={label + ': use arrow keys to read values'}
          onPointerDown={(e) => { pointerFocus.current = true; showAtPointer(e); }}
          onPointerMove={showAtPointer}
          /* Touch: the tooltip stays after the finger lifts (pointerleave fires on lift); it hides on blur instead. */
          onPointerLeave={(e) => { if (e.pointerType === 'mouse') hide(); }}
          onFocus={(e) => {
            // Pointer-initiated focus already showed the tapped point; only keyboard focus falls back to the last point.
            if (pointerFocus.current) { pointerFocus.current = false; return; }
            showAt(cur ?? points.length - 1, pointOf(e.currentTarget));
          }}
          onBlur={() => { pointerFocus.current = false; hide(); }}
          onKeyDown={(e) => {
            const d = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0;
            if (d) { e.preventDefault(); showAt((cur ?? points.length - 1) + d, pointOf(e.currentTarget)); }
          }} />
      </svg>
    </div>
  );
}
