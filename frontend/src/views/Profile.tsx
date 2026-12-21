import type { ProfileData } from '../api';
import { DOW, Heatmap } from '../components/Heatmap';
import { Timeline } from '../components/Timeline';
import { statusMessage, useAnnounce } from '../components/Live';
import { Card, DataTable, ErrorBox, Tile } from '../components/ui';
import { fmtAgo, fmtDur, fmtFull, fmtHours, fmtNum, fmtTime, pad2, timeZone } from '../format';
import { useApi } from '../hooks';
import { globalParams, href } from '../router';
import { GENDER } from '../theme';

export function ProfileView({ uid, params }: { uid: string; params: URLSearchParams }) {
  const gp = globalParams(params);
  const res = useApi<ProfileData>('profile/' + uid, gp);
  const d = res.data;
  useAnnounce(statusMessage(res, d ? `Profile ${d.profile.name || '#' + d.profile.uid}` : null));
  // Back to People with the exact filters the user came from (q, city, age, sort, page…); else the global ones.
  const from = params.get('from');
  const back = from != null ? new URLSearchParams(from) : gp;
  if (res.error) return <ErrorBox message={res.error} />;
  if (!d) return <div className="empty">Loading…</div>;
  const p = d.profile, k = d.kpi;
  const meta = [p.age ? `${p.age} y` : null, p.gender ? GENDER[p.gender].single : null,
    p.seeking ? `seeking ${GENDER[p.seeking].name.toLowerCase()}` : null, [p.city, p.country].filter(Boolean).join(', ')]
    .filter(Boolean).join(' · ');
  const newest = d.sessions.slice().reverse();

  return (
    <div className={res.loading ? 'loading' : ''}>
      <a className="back" href={href('/people', back)}>‹ People</a>
      <div className="profile-head">
        <div className="avatar" aria-hidden="true">{(p.name || '?').trim().charAt(0).toUpperCase()}</div>
        <div>
          <h1>{p.name || `#${p.uid}`}</h1>
          <div className="meta">{meta}</div>
          <div className="meta">{`First seen ${fmtFull(new Date(p.first_seen))} · last seen ${fmtAgo(p.last_seen)}`}</div>
        </div>
        <div className="spacer" />
        {p.url && <a href={p.url} target="_blank" rel="noopener noreferrer">Open on Elmonium ↗</a>}
      </div>

      <div className="grid kpis">
        <Tile hero label="Total online" value={k.total_min < 60 ? fmtDur(k.total_min) : `${(k.total_min / 60).toFixed(1)} h`}
          sub={`≈ ${fmtDur(k.total_min)}, selected period`} />
        <Tile label="Sessions" value={fmtNum(k.sessions)} sub={`${k.days_seen} active day${k.days_seen === 1 ? '' : 's'}`} />
        <Tile label="Average session" value={fmtDur(k.avg_min)} sub={`± ${d.interval_min} min resolution`} />
        <Tile label="Longest session" value={fmtDur(k.longest_min)} />
        <Tile small label="Typical hours" value={fmtHours(k.top_hours)} sub="most frequently online" />
      </div>

      <div className="grid two">
        <Card title="When they are online" sub="share of snapshots online, per weekday & hour"
          table={() => (
            <DataTable headers={['Day', ...Array.from({ length: 24 }, (_, i) => pad2(i))]} numeric={Array.from({ length: 24 }, (_, i) => i + 1)}
              rows={d.heatmap.map((row, i) => [DOW[i], ...row.map((v) => (v == null ? null : Math.round(v * 100) + '%'))])} />
          )}>
          <Heatmap values={d.heatmap} max={1} scaleLabels={['0%', '100%']} label="Share of snapshots online by weekday and hour"
            tooltip={(day, h, v) => (v == null ? { value: 'no snapshots' } : {
              value: Math.round(v * 100) + '%',
              name: `online (${d.heatmap_seen[day][h]} of ${d.heatmap_total[day][h]} snapshots)`,
            })} />
        </Card>
        <Card title="All sessions" sub={newest.length > 300 ? `newest 300 of ${newest.length}` : 'newest first'}>
          <div className="mini-table">
            <DataTable headers={['Start', 'Last seen', '≈ Duration', 'Snapshots']} numeric={[2, 3]}
              rows={newest.slice(0, 300).map((s) => [fmtFull(new Date(s.start)), fmtTime(new Date(s.end)), fmtDur(s.est_min), s.snapshots])} />
          </div>
        </Card>
      </div>

      <div className="grid mt">
        <Card title="Sessions by day" sub={`last 14 days with activity · ${timeZone()} time`}>
          <Timeline sessions={d.sessions} maxDays={14} colorVar={p.gender ? GENDER[p.gender].colorVar : '--accent'}
            describe={(s) => ({
              head: `${fmtFull(new Date(s.start))} – ${fmtTime(new Date(s.end))}`,
              value: `≈ ${fmtDur(s.est_min)}`,
              name: `${s.snapshots} snapshot${s.snapshots === 1 ? '' : 's'}`,
            })} />
        </Card>
      </div>
    </div>
  );
}
