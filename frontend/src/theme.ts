// Theme (light/dark, OS default + manual toggle) and chart colors read from CSS custom properties.
import { createContext, useCallback, useContext, useEffect, useState } from 'react';

export type Theme = 'light' | 'dark';

const media = () => window.matchMedia('(prefers-color-scheme: dark)');

function current(): Theme {
  const t = document.documentElement.getAttribute('data-theme');
  if (t === 'light' || t === 'dark') return t;
  return media().matches ? 'dark' : 'light';
}

export function useThemeState() {
  const [theme, setTheme] = useState<Theme>(current);
  useEffect(() => {
    const mq = media();
    const on = () => setTheme(current());
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  const toggle = useCallback(() => {
    const next: Theme = current() === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('elm-theme', next);
    setTheme(next);
  }, []);
  return { theme, toggle };
}

export const ThemeContext = createContext<Theme>('light');
/** Components that read CSS colors call this so they re-render when the theme flips. */
export const useTheme = () => useContext(ThemeContext);

export const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export const GENDER = {
  M: { name: 'Men', single: 'man', colorVar: '--series-m' },
  F: { name: 'Women', single: 'woman', colorVar: '--series-f' },
} as const;

// Sequential ramp (one hue, blue). Light: more = darker. Dark: more = brighter, low end recedes into the surface.
const RAMP_LIGHT = ['#cce3fd', '#b6d5f8', '#9dc8f7', '#84b9f3', '#6aabf1', '#519ced', '#338ced', '#257de0', '#2370cd',
  '#1b64be', '#1757ac', '#0f4a96', '#0e3d7e'];
const RAMP_DARK = ['#0e3d7e', '#0f4a96', '#1757ac', '#1b64be', '#2370cd', '#257de0', '#338ced', '#519ced', '#6aabf1',
  '#84b9f3', '#9dc8f7'];

const rgb = (hx: string) => { const n = parseInt(hx.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };

export function rampColor(t: number, theme: Theme): string {
  const ramp = theme === 'dark' ? RAMP_DARK : RAMP_LIGHT;
  const x = Math.max(0, Math.min(1, t)) * (ramp.length - 1);
  const i = Math.floor(x), f = x - i;
  if (i >= ramp.length - 1) return ramp[ramp.length - 1];
  const a = rgb(ramp[i]), b = rgb(ramp[i + 1]);
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(',')})`;
}

export const rampGradient = (theme: Theme) =>
  `linear-gradient(90deg,${(theme === 'dark' ? RAMP_DARK : RAMP_LIGHT).join(',')})`;
