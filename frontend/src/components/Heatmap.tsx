// Weekday x hour heatmap on a single-hue sequential ramp. Every cell has its own tooltip. Keyboard: one tab stop
// per heatmap (roving tabindex); arrow keys / Home / End move between cells and the tooltip follows focus.
import { useRef, useState } from 'react';
import { pad2 } from '../format';
import { useWidth } from '../hooks';
import { cssVar, rampColor, rampGradient, useTheme } from '../theme';
import { pointOf, type TipRow, useTooltip } from './Tooltip';

export const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

interface Props {
  values: (number | null)[][];
  max: number;
  scaleLabels: [string, string];
  tooltip: (day: number, hour: number, v: number | null) => TipRow;
  label: string;
}

export function Heatmap({ values, max, scaleLabels, tooltip, label }: Props) {
  const theme = useTheme();
  const [ref, width] = useWidth<HTMLDivElement>();
  const tip = useTooltip();
  const svgRef = useRef<SVGSVGElement>(null);
  const [active, setActive] = useState<[number, number]>([0, 0]);
  // Measured width (320 only until the first measurement); 260 minimum keeps cells tappable on small phones.
  const W = width ? Math.max(260, width) : 320;
  const m = { l: W < 400 ? 30 : 36, t: 18 }, gap = W < 400 ? 1.5 : 2;
  const cw = (W - m.l) / 24, ch = Math.max(18, Math.min(30, cw * 0.9));
  const H = m.t + 7 * ch;
  const labelStep = cw * 3 >= 22 ? 3 : 6;  // hour labels need ~22px each
  const nodata = cssVar('--nodata');
  const rows = values.length, cols = values[0]?.length ?? 0;
  const ad = Math.min(active[0], Math.max(0, rows - 1)), ah = Math.min(active[1], Math.max(0, cols - 1));

  const focusCell = (d: number, h: number) => {
    const el = svgRef.current?.querySelector<SVGRectElement>(`[data-cell="${d}-${h}"]`);
    if (el) el.focus();
  };
  const onKeyDown = (e: React.KeyboardEvent<SVGSVGElement>) => {
    let d = ad, h = ah;
    if (e.key === 'ArrowLeft') h -= 1;
    else if (e.key === 'ArrowRight') h += 1;
    else if (e.key === 'ArrowUp') d -= 1;
    else if (e.key === 'ArrowDown') d += 1;
    else if (e.key === 'Home') h = 0;
    else if (e.key === 'End') h = cols - 1;
    else return;
    e.preventDefault();
    d = Math.max(0, Math.min(rows - 1, d));
    h = Math.max(0, Math.min(cols - 1, h));
    setActive([d, h]);
    focusCell(d, h);
  };

  return (
    <div ref={ref} className="chart">
      <svg ref={svgRef} width={W} height={H} role="group" aria-label={label + ': use arrow keys to move between cells'} onKeyDown={onKeyDown}>
        {Array.from({ length: 24 / labelStep }, (_, i) => i * labelStep).map((h) => (
          <text key={h} x={m.l + h * cw + 2} y={12} aria-hidden="true">{pad2(h)}</text>
        ))}
        {values.map((row, d) => (
          <g key={d}>
            <text x={0} y={m.t + d * ch + ch / 2 + 4} aria-hidden="true">{DOW[d]}</text>
            {row.map((v, h) => {
              const t = tooltip(d, h, v);
              const head = `${DOW[d]} ${pad2(h)}:00–${pad2((h + 1) % 24)}:00`;
              return (
                <rect key={h} className="cell" tabIndex={d === ad && h === ah ? 0 : -1} rx={3} data-cell={`${d}-${h}`}
                  x={m.l + h * cw + gap / 2} y={m.t + d * ch + gap / 2}
                  width={Math.max(1, cw - gap)} height={ch - gap}
                  fill={v == null ? nodata : rampColor(max ? v / max : 0, theme)}
                  aria-label={`${head}: ${t.value} ${t.name ?? ''}`}
                  onPointerMove={(e) => tip.show(pointOf(e), head, [t])}
                  onPointerLeave={(e) => { if (e.pointerType === 'mouse') tip.hide(); }}
                  onFocus={(e) => {
                    setActive([d, h]);
                    // A tap shows the tooltip at the cell (touch fires no pointermove before focus).
                    tip.show(pointOf(e.currentTarget), head, [t]);
                  }}
                  onBlur={tip.hide} />
              );
            })}
          </g>
        ))}
      </svg>
      <div className="scale">
        <span>{scaleLabels[0]}</span>
        <span className="ramp" style={{ background: rampGradient(theme) }} />
        <span>{scaleLabels[1]}</span>
        <span className="nodata" />
        <span>no snapshots</span>
      </div>
    </div>
  );
}
