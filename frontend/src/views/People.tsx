import { useEffect, useRef, useState } from 'react';
import type { Meta, People } from '../api';
import { statusMessage, useAnnounce } from '../components/Live';
import { Card, ErrorBox, FilterBar, PeopleTable } from '../components/ui';
import { fmtNum } from '../format';
import { useApi } from '../hooks';
import { currentRoute, go, withParam } from '../router';

/** Set one People filter on the URL as it is *now* (a deferred commit must not overwrite newer changes). */
function commitParam(key: string, value: string) {
  const { path, params } = currentRoute();
  if (!path.startsWith('/people')) return;
  if ((params.get(key) || '') === value) return;
  go('/people', withParam(params, key, value));
}

/** Text input that updates the URL 350 ms after the user stops typing. */
function DebouncedInput(props: { value: string; onCommit: (v: string) => void; className?: string; placeholder: string; label: string; autoFocus?: boolean }) {
  const [v, setV] = useState(props.value);
  const t = useRef<number | undefined>(undefined);
  const onCommit = useRef(props.onCommit);
  useEffect(() => { onCommit.current = props.onCommit; });
  useEffect(() => setV(props.value), [props.value]);
  useEffect(() => () => window.clearTimeout(t.current), []);
  return (
    <input type="search" className={props.className} placeholder={props.placeholder} aria-label={props.label} value={v} autoFocus={props.autoFocus}
      onChange={(e) => {
        const next = e.target.value;
        setV(next);
        window.clearTimeout(t.current);
        t.current = window.setTimeout(() => onCommit.current(next), 350);
      }} />
  );
}

/** Controlled number input, kept in sync with the URL; commits on blur or Enter. */
function AgeInput({ paramKey, value, placeholder, label }: { paramKey: string; value: string; placeholder: string; label: string }) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  const commit = () => commitParam(paramKey, v.trim());
  return (
    <input type="number" min={18} max={99} placeholder={placeholder} aria-label={label} value={v}
      onChange={(e) => setV(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit(); }} />
  );
}

export function PeopleView({ params, meta }: { params: URLSearchParams; meta: Meta }) {
  const res = useApi<People>('people', params);
  const set = (k: string) => (v: string) => go('/people', withParam(params, k, v));
  const d = res.data;
  const pages = d ? Math.max(1, Math.ceil(d.total / d.page_size)) : 1;
  useAnnounce(statusMessage(res, d ? `${fmtNum(d.total)} profiles, page ${d.page} of ${pages}` : null));

  return (
    <div className={res.loading ? 'loading' : ''}>
      <h1 className="sr-only">People</h1>
      <FilterBar params={params} path="/people" meta={meta} />
      <div className="filters">
        <label className="field">Search
          <DebouncedInput value={params.get('q') || ''} onCommit={(v) => commitParam('q', v)} placeholder="Name, city or id" label="Search" autoFocus={!!params.get('q')} />
        </label>
        <label className="field">City
          <DebouncedInput className="narrow" value={params.get('city') || ''} onCommit={(v) => commitParam('city', v)} placeholder="City" label="City" />
        </label>
        <label className="field">Age
          <AgeInput paramKey="age_min" value={params.get('age_min') || ''} placeholder="from" label="Minimum age" />
          <AgeInput paramKey="age_max" value={params.get('age_max') || ''} placeholder="to" label="Maximum age" />
        </label>
        <label className="field">Seeking
          <select value={params.get('seeking') || ''} onChange={(e) => set('seeking')(e.target.value)}>
            <option value="">Any</option><option value="M">Men</option><option value="F">Women</option>
          </select>
        </label>
        <label className="field">Sort
          <select value={params.get('sort') || 'online'} onChange={(e) => set('sort')(e.target.value)}>
            <option value="online">Most time online</option>
            <option value="sessions">Most sessions</option>
            <option value="recent">Recently seen</option>
            <option value="age">Age</option>
            <option value="name">Name</option>
          </select>
        </label>
      </div>
      {res.error && <ErrorBox message={res.error} />}
      {d && (
        <Card title="People" sub="seen online in the selected period">
          <PeopleTable rows={d.rows} params={params} fromPeople />
          <div className="pager">
            <span>{`${fmtNum(d.total)} profiles · page ${d.page} of ${pages}`}</span>
            <button type="button" disabled={d.page <= 1} onClick={() => go('/people', withParam(params, 'page', d.page - 1))}>‹ Prev</button>
            <button type="button" disabled={d.page >= pages} onClick={() => go('/people', withParam(params, 'page', d.page + 1))}>Next ›</button>
          </div>
        </Card>
      )}
    </div>
  );
}
