// One floating tooltip for the whole app. Values lead (strong), names follow; series keyed with a short line.
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

export interface TipRow {
  value: string;
  name?: string;
  color?: string;
}
interface TipState {
  x: number;
  y: number;
  head?: string;
  rows: TipRow[];
}
interface TipApi {
  show: (pos: { x: number; y: number }, head: string | undefined, rows: TipRow[]) => void;
  hide: () => void;
}

const Ctx = createContext<TipApi>({ show: () => {}, hide: () => {} });
export const useTooltip = () => useContext(Ctx);

/** Position helper: a mouse event or an element (keyboard focus) both become a point. */
export const pointOf = (e: { clientX: number; clientY: number } | Element) =>
  'clientX' in e ? { x: e.clientX, y: e.clientY } : (() => {
    const r = e.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top };
  })();

export function TooltipProvider({ children, resetKey }: { children: React.ReactNode; resetKey?: string }) {
  const [tip, setTip] = useState<TipState | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const show = useCallback<TipApi['show']>((pos, head, rows) => setTip({ ...pos, head, rows }), []);
  const hide = useCallback(() => setTip(null), []);
  const api = useMemo(() => ({ show, hide }), [show, hide]);
  const [style, setStyle] = useState<React.CSSProperties>({});
  useEffect(() => setTip(null), [resetKey]); // navigating away never leaves a stale tooltip behind

  useLayoutEffect(() => {
    const el = ref.current;
    if (!tip || !el) return;
    const w = el.offsetWidth, h = el.offsetHeight;
    let left = tip.x + 14, top = tip.y - h - 12;
    if (left + w > window.innerWidth - 8) left = tip.x - w - 14;
    if (top < 8) top = tip.y + 16;
    setStyle({ left, top });
  }, [tip]);

  return (
    <Ctx.Provider value={api}>
      {children}
      <div ref={ref} className={'tooltip' + (tip ? ' show' : '')} style={style} role="tooltip">
        {tip?.head && <div className="tt-head">{tip.head}</div>}
        {tip?.rows.map((r, i) => (
          <div className="tt-row" key={i}>
            {r.color && <span className="tt-key" style={{ background: r.color }} />}
            <strong>{r.value}</strong>
            {r.name && <span className="tt-name">{r.name}</span>}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
