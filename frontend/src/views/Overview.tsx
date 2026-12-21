import type { Meta, Overview as OverviewData, People, Point } from '../api';
import { Heatmap } from '../components/Heatmap';
import { LineChart, type Series } from '../components/LineChart';
import { statusMessage, useAnnounce } from '../components/Live';
import { Card, DataTable, ErrorBox, FilterBar, PeopleTable, Status, Tile } from '../components/ui';
import { fmtAgo, fmtAxis, fmtFull, fmtNum, fmtTime, pad2, timeZone } from '../format';
import { useApi } from '../hooks';
import { globalParams, withParam } from '../router';
import { GENDER } from '../theme';
import { DOW } from '../components/Heatmap';

export function seriesFor(params: URLSearchParams): Series<Point>[] {
  const g = params.get('gender') as 'M' | 'F' | null;
  return (g ? [g] : (['F', 'M'] as const)).map((k) => ({ key: k, name: GENDER[k].name, colorVar: GENDER[k].colorVar }));
}

export function OverviewView({ params, meta }: { params: URLSearchParams; meta: Meta }) {
  const gp = globalParams(params);
  const ov = useApi<OverviewData>('overview', gp);
  const top = useApi<People>('people', withParam(gp, 'sort', 'online'));
  const err = ov.error || top.error;
  const d = ov.data;
  useAnnounce(statusMessage({ loading: ov.loading || top.loading, error: err }, d ? `Overview: ${fmtNum(d.kpi.online_now)} online now` : null));

  return (
    <div className={ov.loading || top.loading ? 'loading' : ''}>
      <h1 className="sr-only">Overview</h1>
      <FilterBar params={params} path="/" meta={meta} />
      {err && <ErrorBox message={err} />}
      {d && (
        <>
          <div className="grid kpis">
            <Tile hero label="Online now" value={fmtNum(d.kpi.online_now)}
              sub={d.kpi.online_now_at ? 'latest snapshot · ' + fmtTime(new Date(d.kpi.online_now_at)) : 'no data yet'} />
            <Tile label="Average online" value={fmtNum(d.kpi.avg_online)} sub="per snapshot" />
            <Tile label="Peak" value={fmtNum(d.kpi.peak)} sub={d.kpi.peak_at ? fmtFull(new Date(d.kpi.peak_at)) : ''} />
            <Tile label="Profiles seen" value={fmtNum(d.kpi.tracked)} sub="distinct, selected period" />
            <HealthTile d={d} meta={meta} />
          </div>
          <div className="grid stack">
            <Card title="Online over time" sub={`profiles online per snapshot · ${timeZone()} time`}
              table={() => (
                <DataTable headers={['Time', ...seriesFor(params).map((s) => s.name)]} numeric={seriesFor(params).map((_, i) => i + 1)}
                  rows={d.series.map((p) => [fmtFull(new Date(p.t)), ...seriesFor(params).map((s) => fmtNum(p[s.key] as number))])} />
              )}>
              <LineChart points={d.series} series={seriesFor(params)} fmtAxis={fmtAxis} fmtFull={fmtFull} label="Profiles online over time" />
            </Card>
          </div>
          <div className="grid two">
            <HeatCard d={d} />
            <Card title="Most time online" sub="estimated, selected period">
              {top.data && <PeopleTable compact rows={top.data.rows.slice(0, 10)} params={params} />}
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

function HealthTile({ d, meta }: { d: OverviewData; meta: Meta }) {
  const h = d.health;
  const bad = (h.error || 0) + (h.login_failed || 0) + (h.login_backoff || 0);
  const lr = d.last_run;
  return (
    <div className="card tile">
      <div className="label">Collection health</div>
      <div className="health-row">
        <Status kind="good">{fmtNum(h.ok || 0)} ok</Status>
        {bad ? <Status kind="critical">{fmtNum(bad)} failed</Status> : <Status kind="good">no failures</Status>}
      </div>
      <div className="sub">{lr ? `Last run ${fmtAgo(lr.started_at)} · ${lr.status}` : 'No runs yet'}</div>
      <div className="sub">{meta.paused ? 'Paused' : `Every ${meta.interval_minutes >= 60 && meta.interval_minutes % 60 === 0 ? (meta.interval_minutes / 60 === 1 ? 'hour' : meta.interval_minutes / 60 + ' hours') : meta.interval_minutes + ' min'}`}</div>
      {lr && lr.status !== 'ok' && lr.status !== 'running' && lr.error && <div className="sub">{lr.error.slice(0, 120)}</div>}
    </div>
  );
}

function HeatCard({ d }: { d: OverviewData }) {
  const max = Math.max(1, ...d.heatmap.flat().filter((v): v is number => v != null));
  return (
    <Card title="When people are online" sub="average online per weekday & hour"
      table={() => (
        <DataTable headers={['Day', ...Array.from({ length: 24 }, (_, i) => pad2(i))]} numeric={Array.from({ length: 24 }, (_, i) => i + 1)}
          rows={d.heatmap.map((row, i) => [DOW[i], ...row.map((v) => (v == null ? null : fmtNum(v)))])} />
      )}>
      <Heatmap values={d.heatmap} max={max} scaleLabels={['0', fmtNum(max)]} label="Average online by weekday and hour"
        tooltip={(_, __, v) => (v == null ? { value: 'no data' } : { value: fmtNum(v), name: 'online on average' })} />
    </Card>
  );
}
