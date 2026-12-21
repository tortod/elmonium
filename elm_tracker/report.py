"""Analysis CLI: sessions, online-time ranking, hour-of-day patterns.

Usage (from the project folder):
    python -m elm_tracker.report summary
    python -m elm_tracker.report top [--limit 30] [--days 30] [--gender M|F]
    python -m elm_tracker.report profile UID [--days 30]
    python -m elm_tracker.report hours [--days 30]
    python -m elm_tracker.report export-sessions sessions.csv [--days 30]
    python -m elm_tracker.report prune --keep-days 365
"""
import argparse
import csv
import os
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from dotenv import load_dotenv

from . import db

DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


@dataclass
class Session:
    """A stretch of consecutive successful snapshots in which a profile was online."""
    uid: int
    start: datetime
    end: datetime
    snapshots: int
    est_minutes: float


def _ok_runs(conn, since_iso: Optional[str]):
    sql = "SELECT id, started_at, local_hour, local_dow FROM runs WHERE status='ok'"
    params = ()
    if since_iso:
        sql += ' AND started_at >= ?'
        params = (since_iso, )
    return conn.execute(sql + ' ORDER BY started_at', params).fetchall()


def snapshot_interval_minutes(conn, since_iso: Optional[str] = None) -> float:
    """Median gap between successful snapshots (the effective sampling interval)."""
    for window in (since_iso, None):  # fall back to the whole history if the window is too small
        ts = [datetime.fromisoformat(r[1]) for r in _ok_runs(conn, window)]
        gaps = [(b - a).total_seconds() / 60 for a, b in zip(ts, ts[1:])]
        if gaps:
            return statistics.median(gaps)
    return float(os.environ.get('ELM_INTERVAL_MINUTES', 60))


def compute_sessions(conn, since_iso: Optional[str] = None, max_gap_factor: float = 2.5) -> List[Session]:
    """Group sightings into sessions.

    Consecutive *successful* runs where the profile was seen form one session. If two successful runs are more
    than ``max_gap_factor`` × the sampling interval apart (PC off, Elmonium down, failed runs), the chain is broken
    because we don't know what happened in between.

    Duration estimate = (last − first) + one interval: a profile seen in N consecutive snapshots was online
    roughly N intervals (true value lies between N−1 and N+1 intervals).
    """
    runs = _ok_runs(conn, since_iso)
    interval = snapshot_interval_minutes(conn, since_iso)
    seq: Dict[int, int] = {}
    times: Dict[int, datetime] = {}
    s, prev = 0, None
    for rid, started, _, _ in runs:
        t = datetime.fromisoformat(started)
        s += 1 if prev is None or (t - prev).total_seconds() / 60 <= interval * max_gap_factor else 2
        seq[rid], times[rid], prev = s, t, t

    per_uid: Dict[int, List[int]] = defaultdict(list)
    for run_id, uid in conn.execute('SELECT run_id, uid FROM sightings'):
        if run_id in seq:
            per_uid[uid].append(run_id)

    sessions = []
    for uid, run_ids in per_uid.items():
        run_ids.sort(key=lambda r: seq[r])
        chain = [run_ids[0]]
        for rid in run_ids[1:]:
            if seq[rid] == seq[chain[-1]] + 1:
                chain.append(rid)
            else:
                sessions.append(_mk(uid, chain, times, interval))
                chain = [rid]
        sessions.append(_mk(uid, chain, times, interval))
    sessions.sort(key=lambda x: (x.uid, x.start))
    return sessions


def _mk(uid, chain, times, interval) -> Session:
    start, end = times[chain[0]], times[chain[-1]]
    return Session(uid, start, end, len(chain), (end - start).total_seconds() / 60 + interval)


def hour_presence(conn, uid: int, since_iso: Optional[str] = None):
    """{hour: (times_seen, ok_runs_in_that_hour)} — share of snapshots at each local hour the profile was online."""
    runs = _ok_runs(conn, since_iso)
    total = Counter(r[2] for r in runs)
    hour_of = {r[0]: r[2] for r in runs}
    seen = Counter(hour_of[r] for (r, ) in conn.execute('SELECT run_id FROM sightings WHERE uid=?', (uid, ))
                   if r in hour_of)
    return {h: (seen[h], total[h]) for h in range(24)}


def _since(days: Optional[int]) -> Optional[str]:
    return db.iso(datetime.now(timezone.utc) - timedelta(days=days)) if days is not None else None


def _bar(frac: float, width: int = 30) -> str:
    return '#' * round(frac * width)


def _profiles(conn) -> Dict[int, tuple]:
    return {r[0]: r[1:] for r in conn.execute('SELECT uid, name, age, city, gender, country FROM profiles')}


def cmd_summary(conn, _args):
    """Print collection health."""
    for status, n, first, last in conn.execute(
            'SELECT status, COUNT(*), MIN(started_at), MAX(started_at) FROM runs GROUP BY status'):
        print(f'{status:14} {n:6} runs   {first} .. {last}')
    print('profiles seen:', conn.execute('SELECT COUNT(*) FROM profiles').fetchone()[0])
    print('sightings:    ', conn.execute('SELECT COUNT(*) FROM sightings').fetchone()[0])
    print(f'sampling interval (median): {snapshot_interval_minutes(conn):.1f} min')
    row = conn.execute("SELECT AVG(n_online), MAX(n_online) FROM runs WHERE status='ok'").fetchone()
    if row[0] is not None:
        print(f'online per snapshot: avg {row[0]:.0f}, max {row[1]}')


def cmd_top(conn, args):
    """Rank profiles by estimated total online time."""
    since = _since(args.days)
    prof = _profiles(conn)
    agg = defaultdict(lambda: [0, 0.0, Counter()])
    for sess in compute_sessions(conn, since):
        a = agg[sess.uid]
        a[0] += 1
        a[1] += sess.est_minutes
    runs = {r[0]: r[2] for r in _ok_runs(conn, since)}
    for run_id, uid in conn.execute('SELECT run_id, uid FROM sightings'):
        if run_id in runs and uid in agg:
            agg[uid][2][runs[run_id]] += 1
    print(f'{"uid":>9}  {"name":18} {"g":1} {"age":>3}  {"city":14} {"sess":>4} {"total h":>7} {"avg min":>7}'
          '  top hours')
    ranked = [(uid, a) for uid, a in sorted(agg.items(), key=lambda kv: -kv[1][1])
              if not args.gender or prof.get(uid, (None, ) * 5)[3] == args.gender]
    for uid, (n, minutes, hours) in ranked[:args.limit]:
        name, age, city, gender, _ = prof.get(uid, ('?', None, '?', None, None))
        tops = ','.join(f'{h:02d}' for h, _ in hours.most_common(3))
        print(f'{uid:>9}  {name[:18]:18} {gender or "?":1} {age or "":>3}  {(city or "")[:14]:14} {n:>4} '
              f'{minutes / 60:>7.1f} '
              f'{minutes / n:>7.0f}  {tops}')


def cmd_profile(conn, args):
    """Sessions plus hour-of-day and weekday presence for one profile."""
    since = _since(args.days)
    row = conn.execute('SELECT name, age, city, first_seen, last_seen, gender, country FROM profiles WHERE uid=?',
                       (args.uid, )).fetchone()
    if not row:
        sys.exit(f'uid {args.uid} not in database')
    print(f'{row[0]}, {row[1]}, {row[5] or "?"}, {row[2]}, {row[6]}  (first seen {row[3]}, last seen {row[4]})')
    tz = os.environ.get('ELM_TIMEZONE', 'Europe/Sofia')
    from zoneinfo import ZoneInfo  # pylint: disable=import-outside-toplevel
    zone = ZoneInfo(tz)
    sessions = [s for s in compute_sessions(conn, since) if s.uid == args.uid]
    print(f'\n{len(sessions)} sessions, est. {sum(s.est_minutes for s in sessions) / 60:.1f} h total '
          f'(times in {tz})')
    for s in sessions[-25:]:
        print(f'  {s.start.astimezone(zone):%a %Y-%m-%d %H:%M} -> {s.end.astimezone(zone):%H:%M}  '
              f'~{s.est_minutes:.0f} min ({s.snapshots} snapshots)')
    print('\nshare of snapshots online, by local hour:')
    for h, (seen, total) in hour_presence(conn, args.uid, since).items():
        frac = seen / total if total else 0
        print(f'  {h:02d}:00 {frac:5.0%} {_bar(frac)}  ({seen}/{total})')
    runs = {r[0]: r[3] for r in _ok_runs(conn, since)}
    tot = Counter(runs.values())
    seen = Counter(runs[r] for (r, ) in conn.execute('SELECT run_id FROM sightings WHERE uid=?', (args.uid, ))
                   if r in runs)
    print('\nby weekday:')
    for d in range(7):
        frac = seen[d] / tot[d] if tot[d] else 0
        print(f'  {DOW[d]} {frac:5.0%} {_bar(frac)}')


def cmd_hours(conn, args):
    """Average number of online profiles per local hour (activity across all of Elmonium)."""
    rows = conn.execute(
        """SELECT r.local_hour, COUNT(DISTINCT r.id),
                  COUNT(s.uid), SUM(p.gender = 'M'), SUM(p.gender = 'F')
           FROM runs r LEFT JOIN sightings s ON s.run_id = r.id LEFT JOIN profiles p ON p.uid = s.uid
           WHERE r.status = 'ok' AND r.started_at >= ?
           GROUP BY r.local_hour ORDER BY r.local_hour""", (_since(args.days) or '', )).fetchall()
    avgs = [(h, tot / n, (m or 0) / n, (f or 0) / n, n) for h, n, tot, m, f in rows]
    peak = max((a[1] for a in avgs), default=1) or 1
    print('  hour   all    men  women   (avg online per snapshot)')
    for h, a, m, f, n in avgs:
        print(f'  {h:02d}:00 {a:5.0f} {m:6.0f} {f:6.0f}  {_bar(a / peak, 25)}  ({n} snapshots)')


def cmd_export(conn, args):
    """Write sessions to CSV (for Excel / pandas)."""
    prof = _profiles(conn)
    with open(args.path, 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.writer(fh)
        w.writerow(['uid', 'name', 'age', 'gender', 'city', 'country', 'start_utc', 'end_utc', 'snapshots',
                    'est_minutes'])
        for s in compute_sessions(conn, _since(args.days)):
            name, age, city, gender, country = prof.get(s.uid, ('', None, '', None, ''))
            w.writerow([s.uid, name, age, gender, city, country, db.iso(s.start), db.iso(s.end), s.snapshots, round(s.est_minutes)])
    print('written', args.path)


def cmd_prune(conn, args):
    """Data retention: delete snapshots older than --keep-days."""
    n = db.prune(conn, _since(args.keep_days))
    print(f'deleted {n} runs older than {args.keep_days} days')


def _positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError('must be >= 1')
    return n


def main(argv=None):
    """CLI entry point."""
    load_dotenv()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(prog='python -m elm_tracker.report')
    ap.add_argument('--db', default=os.environ.get('ELM_DB_PATH', 'data/elm.sqlite'))
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('summary')
    p = sub.add_parser('top')
    p.add_argument('--limit', type=_positive, default=30)
    p.add_argument('--gender', choices=['M', 'F'])
    p.add_argument('--days', type=_positive)
    p = sub.add_parser('profile')
    p.add_argument('uid', type=int)
    p.add_argument('--days', type=_positive)
    p = sub.add_parser('hours')
    p.add_argument('--days', type=_positive)
    p = sub.add_parser('export-sessions')
    p.add_argument('path')
    p.add_argument('--days', type=_positive)
    p = sub.add_parser('prune')
    p.add_argument('--keep-days', type=_positive, required=True)
    args = ap.parse_args(argv)
    conn = db.connect(args.db)
    {
        'summary': cmd_summary,
        'top': cmd_top,
        'profile': cmd_profile,
        'hours': cmd_hours,
        'export-sessions': cmd_export,
        'prune': cmd_prune,
    }[args.cmd](conn, args)


if __name__ == '__main__':
    main()
