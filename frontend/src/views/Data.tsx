import { useEffect, useState, type MouseEvent } from 'react';
import { api, ApiError } from '../api';
import { useAnnounce } from '../components/Live';
import { Card, DataTable } from '../components/ui';
import './Data.css';

// Same-origin links: the browser sends the session cookie automatically and the server answers with
// Content-Disposition: attachment. A plain link would fail silently once the session has ended (the browser just
// cancels the download), so each click first checks the session: api('me') fires UNAUTHORIZED_EVENT on 401, which
// makes App show the sign-in view and return to #/data afterwards.
const EXPORT = '/api/export/';

function checkSession(): Promise<boolean> {
  return api('me').then(
    () => true,
    (e: unknown) => !(e instanceof ApiError && e.status === 401),
  );
}

function onDownload(e: MouseEvent<HTMLAnchorElement>) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  const target = e.currentTarget.href;
  void checkSession().then((ok) => { if (ok) window.location.assign(target); });
}

const PERIODS = [
  { value: '30', label: 'Last 30 days' },
  { value: '90', label: 'Last 90 days' },
  { value: 'all', label: 'All time' },
] as const;
type Period = (typeof PERIODS)[number]['value'];

const PROFILE_COLUMNS: [string, string][] = [
  ['uid', 'Profile id on Elmonium (stable; names are not unique)'],
  ['name', 'Display name'],
  ['age', 'Age in years (empty if not shown)'],
  ['gender', 'M or F'],
  ['seeking', 'M, F or empty (not stated)'],
  ['city', 'City'],
  ['country', 'Country'],
  ['first_seen', 'First snapshot the profile appeared in (ISO 8601, UTC)'],
  ['last_seen', 'Latest snapshot the profile appeared in (ISO 8601, UTC)'],
];

const SESSION_COLUMNS: [string, string][] = [
  ['uid', 'Profile id (joins to profiles.csv)'],
  ['name', 'Display name, for convenience'],
  ['start_at', 'First snapshot of the session (ISO 8601, UTC)'],
  ['end_at', 'Last snapshot of the session (ISO 8601, UTC)'],
  ['snapshots', 'Number of consecutive snapshots the profile was online'],
  ['est_minutes', 'Estimated duration in minutes (± one collection interval)'],
];

function Columns({ cols }: { cols: [string, string][] }) {
  return (
    <details className="data-cols">
      <summary>Columns</summary>
      <div className="mini-table">
        <DataTable headers={['Column', 'Meaning']} numeric={[]} rows={cols.map(([c, m]) => [c, m])} />
      </div>
    </details>
  );
}

export function Data() {
  const [period, setPeriod] = useState<Period>('30');
  useAnnounce('Data and exports');
  // Notice an ended session as soon as the page opens, not only when a download is tapped.
  useEffect(() => { void checkSession(); }, []);
  const sessionsHref = EXPORT + 'sessions.csv?days=' + period;

  return (
    <div className="data-page">
      <h1>Data</h1>
      <p className="data-intro">
        The Elmonium tracker stores, for every scheduled snapshot of Elmonium's public "online now" list, the name, age, gender,
        what they are seeking, city and country of each listed profile, plus when the snapshot was taken. From that it
        derives online sessions and per-hour statistics. Everything lives in one SQLite database on this machine; nothing
        is sent anywhere else.
      </p>

      <div className="data-note" role="note">
        <strong>Personal data.</strong> These files contain information about real people. Keep them private, do not
        share or publish them, and delete copies you no longer need.
      </div>

      <div className="grid data-grid">
        <Card title="Profiles" sub="CSV · one row per profile ever seen">
          <p className="data-text">
            Opens in Excel (UTF-8 with BOM, so Cyrillic names display correctly). Text cells that start with = + - or @
            get a leading apostrophe, so Excel shows them as text instead of running them as formulas.
          </p>
          <a className="data-btn" href={EXPORT + 'profiles.csv'} download onClick={onDownload}>
            Download profiles.csv
          </a>
          <Columns cols={PROFILE_COLUMNS} />
        </Card>

        <Card title="Sessions" sub="CSV · one row per online session">
          <p className="data-text">
            A session is a run of consecutive snapshots in which a profile was online.
          </p>
          <div className="data-actions">
            <label className="field">
              Period
              <select value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
                {PERIODS.map((p) => (
                  <option key={p.value} value={p.value}>{p.label}</option>
                ))}
              </select>
            </label>
            <a className="data-btn" href={sessionsHref} download onClick={onDownload}>
              Download sessions.csv
            </a>
          </div>
          <Columns cols={SESSION_COLUMNS} />
        </Card>

        <Card title="Full database" sub="SQLite · everything, including raw snapshots">
          <p className="data-text">
            A consistent copy of the whole database, taken while the tracker keeps running. Open it with a tool such as
            DB Browser for SQLite. Tables: runs, profiles, sightings, sessions, run_counts, uid_hours.
          </p>
          <a className="data-btn" href={EXPORT + 'database'} download onClick={onDownload}>
            Download database (.sqlite)
          </a>
          <p className="data-text data-warn">Contains all personal data collected so far — keep it private.</p>
        </Card>
      </div>
    </div>
  );
}
