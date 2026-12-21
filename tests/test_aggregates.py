"""Incremental aggregates (sessions, run_counts, uid_hours) must equal a from-scratch computation."""
# pylint: disable=missing-function-docstring
import sqlite3

import pytest

from elm_tracker import db, demo, passwords, report, web


@pytest.fixture(scope='module')
def demo_path(tmp_path_factory):
    path = str(tmp_path_factory.mktemp('agg') / 'demo.sqlite')
    demo.build(path, n_profiles=80, days=3)
    return path


def _sessions(conn):
    return sorted(conn.execute('SELECT uid, start_at, end_at, snapshots FROM sessions').fetchall())


def test_sessions_table_matches_compute_sessions(demo_path):
    conn = db.connect(demo_path)
    ref = sorted((s.uid, db.iso(s.start), db.iso(s.end), s.snapshots) for s in report.compute_sessions(conn))
    assert ref and _sessions(conn) == ref


def test_run_counts_match_runs(demo_path):
    conn = db.connect(demo_path)
    bad = conn.execute("""SELECT r.id FROM runs r LEFT JOIN (SELECT run_id, SUM(n) n FROM run_counts GROUP BY 1) c
                          ON c.run_id = r.id WHERE r.status = 'ok' AND COALESCE(c.n, 0) != r.n_online""").fetchall()
    assert not bad
    assert conn.execute("SELECT COUNT(*) FROM run_counts rc JOIN runs r ON r.id = rc.run_id "
                        "WHERE r.status != 'ok'").fetchone()[0] == 0


def test_uid_hours_match_sightings(demo_path):
    conn = db.connect(demo_path)
    raw = conn.execute("""SELECT s.uid, r.local_dow, r.local_hour, COUNT(*) FROM sightings s
                          JOIN runs r ON r.id = s.run_id WHERE r.status = 'ok' GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""")
    assert raw.fetchall() == conn.execute('SELECT uid, local_dow, local_hour, n FROM uid_hours ORDER BY 1, 2, 3'
                                          ).fetchall()


def test_rebuild_is_identical_and_migration_triggers_it(demo_path):
    conn = db.connect(demo_path)
    before, v0 = _sessions(conn), db.data_version(conn)
    db.rebuild_aggregates(conn)
    assert _sessions(conn) == before and db.data_version(conn) > v0
    conn.execute('DELETE FROM sessions')
    conn.execute('PRAGMA user_version = 1')  # simulate a v1 database
    conn.commit()
    conn.close()
    conn = db.connect(demo_path)
    assert _sessions(conn) == before
    assert conn.execute('PRAGMA user_version').fetchone()[0] == db.SCHEMA_VERSION


HDR = {'X-Requested-With': 'elmonium'}


def _clear_auth_env(monkeypatch):
    for key in ('ELM_ADMIN_USER', 'ELM_ADMIN_PASSWORD_HASH', 'ELM_SECRET_KEY', 'ELM_WEB_ALLOW_NO_AUTH',
                'ELM_WEB_USER', 'ELM_WEB_PASSWORD'):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope='module')
def admin_hash():
    return passwords.hash_password('correct horse battery')


def test_web_fails_closed_without_credentials(demo_path, monkeypatch):
    monkeypatch.setenv('ELM_DB_PATH', demo_path)
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv('ELM_ADMIN_USER', 'admin')
    monkeypatch.setenv('ELM_SECRET_KEY', 'ab' * 32)  # hash missing -> still closed
    with web.app.test_client() as c:
        assert c.get('/healthz').status_code == 200
        for path in ('/api/meta', '/api/overview', '/api/people', '/api/export/database'):
            r = c.get(path)
            assert r.status_code == 503 and 'admin-password' in r.json['error']
        assert c.post('/api/login', json={'username': 'admin', 'password': 'x'}, headers=HDR).status_code == 503
        monkeypatch.setenv('ELM_WEB_ALLOW_NO_AUTH', '1')
        assert c.get('/api/meta').status_code == 200
    monkeypatch.delenv('ELM_WEB_ALLOW_NO_AUTH')
    with pytest.raises(SystemExit):
        web.main()


def test_web_cache_invalidates_on_new_data(demo_path, monkeypatch, admin_hash):
    monkeypatch.setenv('ELM_DB_PATH', demo_path)
    _clear_auth_env(monkeypatch)
    monkeypatch.setenv('ELM_ADMIN_USER', 'admin')
    monkeypatch.setenv('ELM_ADMIN_PASSWORD_HASH', admin_hash)
    monkeypatch.setenv('ELM_SECRET_KEY', 'cd' * 32)
    with web.app.test_client() as c:
        assert c.get('/api/meta').status_code == 401
        bad = c.post('/api/login', json={'username': 'admin', 'password': 'wrong', 'remember': False}, headers=HDR)
        assert bad.status_code == 401
        r = c.post('/api/login', json={'username': 'admin', 'password': 'correct horse battery', 'remember': False},
                   headers=HDR)
        assert r.status_code == 200 and r.json['user'] == 'admin'
        n0 = c.get('/api/meta').json['ok_runs']
        conn = db.connect(demo_path)
        conn.execute("UPDATE runs SET status = 'error' WHERE id = (SELECT MAX(id) FROM runs WHERE status = 'ok')")
        conn.commit()
        db.rebuild_aggregates(conn)  # bumps data_version
        conn.close()
        assert c.get('/api/meta').json['ok_runs'] == n0 - 1
        assert c.get('/api/people?page=x').status_code == 400
        assert c.get('/api/people?age_min=-5').status_code == 400
        assert c.get('/api/overview?days=0').status_code == 400


def test_cache_single_flight():
    import threading  # pylint: disable=import-outside-toplevel
    cache, calls = web._Cache(2), []  # pylint: disable=protected-access
    gate = threading.Event()

    def build():
        calls.append(1)
        gate.wait(2)
        return 42

    out = []
    ts = [threading.Thread(target=lambda: out.append(cache.get(('k', ), build))) for _ in range(5)]
    for t in ts:
        t.start()
    gate.set()
    for t in ts:
        t.join()
    assert out == [42] * 5 and len(calls) == 1
    assert sqlite3  # keep import used
