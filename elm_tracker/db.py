"""SQLite storage.

Raw data: runs (one per snapshot), profiles (latest known data), sightings (who was online in which run).
Aggregates, maintained incrementally by finish_run so the dashboard never scans the full history:
  run_counts  (run_id, gender, country) -> n         online-over-time + heatmap, filterable
  sessions    one row per continuous online stretch  people list, profile sessions, durations
  uid_hours   (uid, dow, hour) -> times seen          typical hours
  kv          data_version (cache invalidation)
"""
import os
import sqlite3
import statistics
from datetime import datetime
from typing import Iterable

from .parser import Profile

SCHEMA_VERSION = 2
MAX_GAP_FACTOR = 2.5  # successful snapshots further apart than this x interval break a session (PC off, outage)

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,          -- UTC ISO-8601
    finished_at  TEXT,
    local_hour   INTEGER NOT NULL,       -- 0-23 in ELM_TIMEZONE
    local_dow    INTEGER NOT NULL,       -- 0=Mon .. 6=Sun in ELM_TIMEZONE
    status       TEXT NOT NULL,          -- running | ok | login_failed | login_backoff | error
    pages        INTEGER DEFAULT 0,
    n_online     INTEGER DEFAULT 0,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS ix_runs_status_started ON runs(status, started_at);

CREATE TABLE IF NOT EXISTS profiles (
    uid          INTEGER PRIMARY KEY,    -- Elmonium's profile id (stable; names are not unique)
    name         TEXT,
    age          INTEGER,
    gender       TEXT,                   -- 'M' | 'F'
    seeking      TEXT,                   -- 'M' | 'F' | NULL (not stated)
    city         TEXT,
    country      TEXT,
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sightings (
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    uid          INTEGER NOT NULL REFERENCES profiles(uid) ON DELETE CASCADE,
    PRIMARY KEY (run_id, uid)
);
CREATE INDEX IF NOT EXISTS ix_sightings_uid ON sightings(uid, run_id);

CREATE TABLE IF NOT EXISTS run_counts (
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    gender       TEXT NOT NULL,          -- 'M' | 'F' | '?'
    country      TEXT NOT NULL,
    n            INTEGER NOT NULL,
    PRIMARY KEY (run_id, gender, country)
);

CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          INTEGER NOT NULL REFERENCES profiles(uid) ON DELETE CASCADE,
    start_run_id INTEGER NOT NULL,
    end_run_id   INTEGER NOT NULL,
    start_at     TEXT NOT NULL,
    end_at       TEXT NOT NULL,          -- time of the last snapshot the profile was seen in
    snapshots    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sessions_uid_end ON sessions(uid, end_run_id);
CREATE INDEX IF NOT EXISTS ix_sessions_end_at ON sessions(end_at);

CREATE TABLE IF NOT EXISTS uid_hours (
    uid          INTEGER NOT NULL REFERENCES profiles(uid) ON DELETE CASCADE,
    local_dow    INTEGER NOT NULL,
    local_hour   INTEGER NOT NULL,
    n            INTEGER NOT NULL,
    PRIMARY KEY (uid, local_dow, local_hour)
);

CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: str) -> sqlite3.Connection:
    """Open (and create / migrate if needed) the database."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute('PRAGMA journal_mode=WAL')  # readers (dashboard) never block the scraper
    conn.execute('PRAGMA foreign_keys=ON')
    conn.executescript(SCHEMA)
    if conn.execute('PRAGMA user_version').fetchone()[0] < SCHEMA_VERSION:
        rebuild_aggregates(conn)
        conn.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
    return conn


def iso(dt: datetime) -> str:
    """UTC ISO string with seconds precision."""
    return dt.replace(microsecond=0).isoformat()


def data_version(conn: sqlite3.Connection) -> int:
    """Bumped on every change that affects analysis results (cache key for the dashboard)."""
    row = conn.execute("SELECT value FROM kv WHERE key='data_version'").fetchone()
    return int(row[0]) if row else 0


def _bump(conn: sqlite3.Connection):
    conn.execute("INSERT INTO kv(key, value) VALUES ('data_version', '1') "
                 "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1")


def start_run(conn: sqlite3.Connection, started_utc: datetime, local_dt: datetime) -> int:
    """Insert a run row in 'running' state and return its id."""
    cur = conn.execute('INSERT INTO runs(started_at, local_hour, local_dow, status) VALUES (?,?,?,?)',
                       (iso(started_utc), local_dt.hour, local_dt.weekday(), 'running'))
    conn.commit()
    return cur.lastrowid


def _recent_interval_minutes(conn: sqlite3.Connection, before_id: int) -> float:
    """Median gap of the last ~25 successful runs (the effective sampling interval)."""
    ts = [datetime.fromisoformat(r[0]) for r in conn.execute(
        "SELECT started_at FROM runs WHERE status='ok' AND id < ? ORDER BY id DESC LIMIT 25", (before_id, ))]
    gaps = [(a - b).total_seconds() / 60 for a, b in zip(ts, ts[1:])]
    return statistics.median(gaps) if gaps else float(os.environ.get('ELM_INTERVAL_MINUTES', 60))


def _add_to_aggregates(conn, run_id, started_at, dow, hour, uids_meta, prev):
    """Fold one successful run into run_counts, sessions and uid_hours.

    ``uids_meta``: [(uid, gender, country)]. ``prev``: (run_id, started_at) of the previous successful run or None.
    """
    counts = {}
    for uid, gender, country in uids_meta:
        key = (gender if gender in ('M', 'F') else '?', country or '')
        counts[key] = counts.get(key, 0) + 1
    conn.executemany('INSERT OR REPLACE INTO run_counts(run_id, gender, country, n) VALUES (?,?,?,?)',
                     [(run_id, g, c, n) for (g, c), n in counts.items()])
    conn.executemany(
        'INSERT INTO uid_hours(uid, local_dow, local_hour, n) VALUES (?,?,?,1) '
        'ON CONFLICT(uid, local_dow, local_hour) DO UPDATE SET n = n + 1', [(u, dow, hour) for u, _, _ in uids_meta])
    chain = False
    if prev is not None:
        gap = (datetime.fromisoformat(started_at) - datetime.fromisoformat(prev[1])).total_seconds() / 60
        chain = gap <= MAX_GAP_FACTOR * _recent_interval_minutes(conn, run_id)
    for uid, _, _ in uids_meta:
        extended = chain and conn.execute(
            'UPDATE sessions SET end_run_id=?, end_at=?, snapshots=snapshots+1 WHERE uid=? AND end_run_id=?',
            (run_id, started_at, uid, prev[0])).rowcount
        if not extended:
            conn.execute(
                'INSERT INTO sessions(uid, start_run_id, end_run_id, start_at, end_at, snapshots) VALUES (?,?,?,?,?,1)',
                (uid, run_id, run_id, started_at, started_at))


def _prev_ok(conn, run_id):
    return conn.execute("SELECT id, started_at FROM runs WHERE status='ok' AND id < ? ORDER BY id DESC LIMIT 1",
                        (run_id, )).fetchone()


def finish_run(conn: sqlite3.Connection,
               run_id: int,
               finished_utc: datetime,
               status: str,
               pages: int = 0,
               profiles: Iterable[Profile] = (),
               error: str = None) -> int:
    """Store results atomically. Only profiles with ``online=True`` become sightings. Returns n_online."""
    started_at, dow, hour = conn.execute('SELECT started_at, local_dow, local_hour FROM runs WHERE id=?',
                                         (run_id, )).fetchone()
    online = [p for p in profiles if p.online] if status == 'ok' else []
    with conn:
        for p in online:
            conn.execute(
                """INSERT INTO profiles(uid, name, age, gender, seeking, city, country, first_seen, last_seen)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(uid) DO UPDATE SET name=excluded.name, age=COALESCE(excluded.age, profiles.age),
                       gender=COALESCE(excluded.gender, profiles.gender), seeking=excluded.seeking,
                       city=COALESCE(NULLIF(excluded.city, ''), profiles.city),
                       country=COALESCE(NULLIF(excluded.country, ''), profiles.country),
                       last_seen=excluded.last_seen""",
                (p.uid, p.name, p.age, p.gender, p.seeking, p.city, p.country, started_at, started_at))
            conn.execute('INSERT OR IGNORE INTO sightings(run_id, uid) VALUES (?,?)', (run_id, p.uid))
        if status == 'ok':
            meta = conn.execute(
                'SELECT s.uid, p.gender, p.country FROM sightings s JOIN profiles p ON p.uid = s.uid WHERE s.run_id=?',
                (run_id, )).fetchall()
            _add_to_aggregates(conn, run_id, started_at, dow, hour, meta, _prev_ok(conn, run_id))
        conn.execute('UPDATE runs SET finished_at=?, status=?, pages=?, n_online=?, error=? WHERE id=?',
                     (iso(finished_utc), status, pages, len(online), error, run_id))
        _bump(conn)
    return len(online)


def rebuild_aggregates(conn: sqlite3.Connection):
    """Recompute all aggregates from raw data (migration, after prune). Streams run by run."""
    with conn:
        conn.execute('DELETE FROM run_counts')
        conn.execute('DELETE FROM sessions')
        conn.execute('DELETE FROM uid_hours')
        prev = None
        runs = conn.execute("SELECT id, started_at, local_dow, local_hour FROM runs WHERE status='ok' ORDER BY id")
        for run_id, started_at, dow, hour in runs.fetchall():
            meta = conn.execute(
                'SELECT s.uid, p.gender, p.country FROM sightings s JOIN profiles p ON p.uid = s.uid WHERE s.run_id=?',
                (run_id, )).fetchall()
            _add_to_aggregates(conn, run_id, started_at, dow, hour, meta, prev)
            prev = (run_id, started_at)
        _bump(conn)


def mark_stale_running(conn: sqlite3.Connection) -> int:
    """Runs still 'running' when a new run starts were killed (timeout/power loss): mark them as errors."""
    with conn:
        return conn.execute("UPDATE runs SET status='error', error='interrupted (process killed)' "
                            "WHERE status='running'").rowcount


def recent_statuses(conn: sqlite3.Connection, limit: int = 10):
    """[(status, started_at)] of the most recent finished runs, newest first."""
    return conn.execute("SELECT status, started_at FROM runs WHERE status != 'running' ORDER BY id DESC LIMIT ?",
                        (limit, )).fetchall()


def prune(conn: sqlite3.Connection, before_utc_iso: str) -> int:
    """Delete runs (and their sightings) older than the cutoff, then orphaned profiles. Returns runs deleted."""
    if not before_utc_iso:
        raise ValueError('prune needs a cutoff timestamp')
    with conn:
        n = conn.execute('DELETE FROM runs WHERE started_at < ?', (before_utc_iso, )).rowcount
        conn.execute('DELETE FROM profiles WHERE uid NOT IN (SELECT DISTINCT uid FROM sightings)')
    rebuild_aggregates(conn)
    conn.execute('VACUUM')
    return n
