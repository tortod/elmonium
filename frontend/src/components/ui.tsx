import { useState } from 'react';
import type { Gender, Meta, PersonRow } from '../api';
import { fmtAgo, fmtDur, fmtFull, fmtHours, fmtNum } from '../format';
import { globalParams, go, href, withParam } from '../router';
import { cssVar, GENDER, useTheme } from '../theme';

// ---------------------------------------------------------------- card with chart <-> table toggle
export function Card(props: { title: string; sub?: string; children: React.ReactNode; table?: () => React.ReactNode; className?: string }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className={'card ' + (props.className ?? '')}>
      <div className="card-head">
        <div className="card-title">{props.title}</div>
        {props.sub && <div className="card-sub">{props.sub}</div>}
        <div className="spacer" />
        {props.table && (
          <button type="button" className="link-btn" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
            {asTable ? 'Chart' : 'Table'}
          </button>
        )}
      </div>
      {asTable && props.table ? <div className="mini-table">{props.table()}</div> : props.children}
    </section>
  );
}

export function Tile({ label, value, sub, hero, small }: { label: string; value: string; sub?: React.ReactNode; hero?: boolean; small?: boolean }) {
  return (
    <div className={'card tile' + (hero ? ' hero' : '') + (small ? ' small' : '')}>
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  );
}

// ---------------------------------------------------------------- status (icon + label, never color alone)
type StatusKind = 'good' | 'warning' | 'critical';
export function Status({ kind, children }: { kind: StatusKind; children: React.ReactNode }) {
  useTheme();
  const fill = cssVar({ good: '--good', warning: '--warning', critical: '--critical' }[kind]);
  const d = kind === 'good' ? 'M4.5 8.2l2.2 2.2 4.8-4.8' : kind === 'warning' ? 'M8 4.5v4.2M8 11.2v.3' : 'M5.5 5.5l5 5m0-5l-5 5';
  return (
    <span className="status">
      <svg width={14} height={14} viewBox="0 0 16 16" aria-hidden="true">
        <circle cx={8} cy={8} r={7} fill={fill} />
        <path d={d} stroke={kind === 'warning' ? '#0b0b0b' : '#fff'} strokeWidth={1.8} fill="none" strokeLinecap="round" />
      </svg>
      {children}
    </span>
  );
}

export function GenderBadge({ g }: { g: Gender | null }) {
  useTheme();
  if (!g) return <span className="muted">–</span>;
  return <span className="g-badge"><span className="g-dot" style={{ background: cssVar(GENDER[g].colorVar) }} />{GENDER[g].name}</span>;
}

// ---------------------------------------------------------------- global filter row (period, gender, country)
const PERIODS: [string, string][] = [['1', '24 h'], ['7', '7 days'], ['30', '30 days'], ['90', '90 days'], ['all', 'All']];

export function FilterBar({ params, path, meta }: { params: URLSearchParams; path: string; meta: Meta }) {
  const days = params.get('days') || '30';
  return (
    <div className="filters">
      <div className="seg" role="group" aria-label="Period">
        {PERIODS.map(([v, label]) => (
          <button key={v} type="button" aria-pressed={v === days} onClick={() => go(path, withParam(params, 'days', v))}>{label}</button>
        ))}
      </div>
      <label className="field">Gender
        <select value={params.get('gender') || ''} onChange={(e) => go(path, withParam(params, 'gender', e.target.value))}>
          <option value="">Everyone</option><option value="F">Women</option><option value="M">Men</option>
        </select>
      </label>
      <label className="field">Country
        <select value={params.get('country') || ''} onChange={(e) => go(path, withParam(params, 'country', e.target.value))}>
          <option value="">All countries</option>
          {meta.countries.map((c) => <option key={c.name} value={c.name}>{`${c.name} (${fmtNum(c.n)})`}</option>)}
        </select>
      </label>
    </div>
  );
}

// ---------------------------------------------------------------- tables
export function DataTable({ headers, rows, numeric }: { headers: string[]; rows: (string | number | null)[][]; numeric: number[] }) {
  return (
    <table>
      <thead><tr>{headers.map((x, i) => <th key={i} className={numeric.includes(i) ? 'num' : ''}>{x}</th>)}</tr></thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>{r.map((x, j) => <td key={j} className={numeric.includes(j) ? 'num' : ''}>{x == null ? '–' : x}</td>)}</tr>
        ))}
      </tbody>
    </table>
  );
}

/** Link to a profile. From the People view pass `fromPeople` so the profile's back link restores every filter. */
export function profileHref(uid: number, params: URLSearchParams, fromPeople?: boolean) {
  const p = globalParams(params);
  if (fromPeople) p.set('from', params.toString());
  return href('/p/' + uid, p);
}

export function PeopleTable({ rows, params, compact, fromPeople }: { rows: PersonRow[]; params: URLSearchParams; compact?: boolean; fromPeople?: boolean }) {
  if (!rows.length) return <div className="empty">No profiles match.</div>;
  const maxMin = Math.max(1, ...rows.map((r) => r.total_min));
  const open = (uid: number) => { window.location.hash = profileHref(uid, params, fromPeople); };
  return (
    <div className="table-wrap">
      <table className={compact ? 'people-compact' : undefined}>
        <thead>
          <tr>
            <th>Name</th><th className="num">Age</th>
            {!compact && <><th>Gender</th><th>Seeking</th></>}
            <th className="col-city">City</th>
            {!compact && <><th>Country</th><th className="num">Sessions</th></>}
            <th className="num">Total online</th>
            {!compact && <><th className="num">Avg session</th><th>Typical hours</th><th>Last seen</th></>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.uid} className="clickable" onClick={(e) => { if ((e.target as HTMLElement).tagName !== 'A') open(r.uid); }}>
              <td><a href={profileHref(r.uid, params, fromPeople)}>{r.name || `#${r.uid}`}</a></td>
              <td className="num">{r.age ?? '–'}</td>
              {!compact && <><td><GenderBadge g={r.gender} /></td><td><GenderBadge g={r.seeking} /></td></>}
              <td className="col-city">{r.city || '–'}</td>
              {!compact && <><td>{r.country || '–'}</td><td className="num">{fmtNum(r.sessions)}</td></>}
              <td className="num">
                {fmtDur(r.total_min)}
                <span className="meter" aria-hidden="true"><span style={{ width: Math.max(2, (r.total_min / maxMin) * 100) + '%' }} /></span>
              </td>
              {!compact && (
                <>
                  <td className="num">{fmtDur(r.avg_min)}</td>
                  <td>{fmtHours(r.top_hours)}</td>
                  <td title={fmtFull(new Date(r.last_seen))}>{fmtAgo(r.last_seen)}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ErrorBox({ message, title, children }: { message: string; title?: string; children?: React.ReactNode }) {
  return (
    <div className="error-box">
      <Status kind="critical">{title ?? 'Could not load data'}</Status>
      <div className="muted">{message}</div>
      {children}
    </div>
  );
}
