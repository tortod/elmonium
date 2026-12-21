"""Dashboard login, sessions, rate limiting, CSRF guard, data export and password hashing."""
# pylint: disable=missing-function-docstring,redefined-outer-name,protected-access
import csv
import glob
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

import pytest

from elm_tracker import demo, passwords, web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN, PASSWORD = 'admin', 'correct horse battery'
HEADERS = {'X-Requested-With': 'elmonium'}
DATA_ENDPOINTS = ('/api/meta', '/api/overview', '/api/people', '/api/profile/1', '/api/export/profiles.csv',
                  '/api/export/sessions.csv', '/api/export/database')
PW_HASH = passwords.hash_password(PASSWORD)


def login(client, username=ADMIN, password=PASSWORD, remember=False, ip='10.0.0.1'):
    return client.post('/api/login',
                       json={
                           'username': username,
                           'password': password,
                           'remember': remember
                       },
                       headers=HEADERS,
                       environ_base={'REMOTE_ADDR': ip})


def set_cookie_header(resp):
    return next(v for k, v in resp.headers.items() if k == 'Set-Cookie' and v.startswith('elmonium_session='))


@pytest.fixture(scope='module')
def demo_db(tmp_path_factory):
    path = str(tmp_path_factory.mktemp('auth') / 'demo.sqlite')
    demo.build(path, n_profiles=30, days=2)
    return path


@pytest.fixture
def env(demo_db, monkeypatch):
    monkeypatch.setenv('ELM_DB_PATH', demo_db)
    monkeypatch.setenv('ELM_ADMIN_USER', ADMIN)
    monkeypatch.setenv('ELM_ADMIN_PASSWORD_HASH', PW_HASH)
    monkeypatch.setenv('ELM_SECRET_KEY', 'ab' * 32)
    for name in ('ELM_WEB_ALLOW_NO_AUTH', 'ELM_COOKIE_SECURE', 'ELM_SESSION_HOURS', 'ELM_WEB_USER',
                 'ELM_WEB_PASSWORD'):
        monkeypatch.delenv(name, raising=False)
    web._limiter.reset()
    web._limiter.clock = time.monotonic
    yield monkeypatch
    web._limiter.reset()
    web._limiter.clock = time.monotonic


@pytest.fixture
def client(env):  # pylint: disable=unused-argument
    with web.app.test_client() as c:
        yield c


@pytest.fixture
def authed(client):
    assert login(client).status_code == 200
    return client


# ---------------------------------------------------------------- fail closed / public routes


@pytest.mark.parametrize('missing', ['ELM_ADMIN_PASSWORD_HASH', 'ELM_SECRET_KEY'])
def test_fail_closed_without_admin_login(client, env, missing):
    env.delenv(missing)
    for path in DATA_ENDPOINTS + ('/api/me', ):
        r = client.get(path)
        assert r.status_code == 503, path
        assert r.json == {'error': 'Admin login not configured: run sudo elmctl admin-password'}
    assert login(client).status_code == 503
    assert client.get('/healthz').status_code == 200
    assert client.get('/').status_code == 200  # the SPA shell holds no data
    with pytest.raises(SystemExit):
        web.main()


def test_no_auth_demo_mode(client, env):
    env.delenv('ELM_ADMIN_PASSWORD_HASH')
    env.setenv('ELM_WEB_ALLOW_NO_AUTH', '1')
    assert client.get('/api/meta').status_code == 200
    assert client.get('/api/me').json == {'user': 'demo'}


def test_allow_no_auth_ignored_when_login_configured(client, env):
    env.setenv('ELM_WEB_ALLOW_NO_AUTH', '1')
    assert client.get('/api/meta').status_code == 401


def test_healthz_public_and_data_free(client):
    r = client.get('/healthz')
    assert r.status_code == 200 and r.json == {'ok': True}
    assert r.headers['Cache-Control'] == 'no-store'


def test_every_data_endpoint_needs_session(client):
    for path in DATA_ENDPOINTS:
        r = client.get(path)
        assert r.status_code == 401 and r.json == {'error': 'login required'}, path
        assert 'WWW-Authenticate' not in r.headers  # no browser Basic-auth popup any more
    assert client.get('/api/me').status_code == 401


def test_static_and_shell_public(client):
    assert client.get('/').status_code == 200
    assert client.get('/static/does-not-exist.js').status_code == 404


# ---------------------------------------------------------------- login / logout / session


def test_login_ok_sets_session(client):
    r = login(client)
    assert r.status_code == 200 and r.json == {'user': ADMIN}
    assert client.get('/api/me').json == {'user': ADMIN}
    assert client.get('/api/meta').json['user'] == ADMIN


def test_login_wrong_password_or_user(client):
    for user, pw in ((ADMIN, 'nope'), ('root', PASSWORD), ('', ''), (ADMIN, '')):
        r = login(client, user, pw)
        assert r.status_code == 401 and r.json == {'error': 'Wrong username or password'}
        assert not any(k == 'Set-Cookie' for k, _ in r.headers.items())
    assert client.get('/api/me').status_code == 401


def test_login_bad_bodies(client):
    assert client.post('/api/login', data='x', headers=HEADERS).status_code == 400  # not JSON
    assert client.post('/api/login', json=[1], headers=HEADERS).status_code == 400
    assert client.post('/api/login', json={'username': 1, 'password': None}, headers=HEADERS).status_code == 401


def test_csrf_header_required(client):
    r = client.post('/api/login', json={'username': ADMIN, 'password': PASSWORD})
    assert r.status_code == 400
    r = client.post('/api/login', data={'username': ADMIN, 'password': PASSWORD}, headers=HEADERS)  # form post
    assert r.status_code == 400
    assert client.post('/api/login', json={'username': ADMIN, 'password': PASSWORD},
                       headers={'X-Requested-With': 'XMLHttpRequest'}).status_code == 400
    assert client.get('/api/me').status_code == 401
    assert login(client).status_code == 200
    assert client.post('/api/logout').status_code == 400
    assert client.get('/api/me').status_code == 200


def test_logout(authed):
    r = authed.post('/api/logout', headers=HEADERS)
    assert r.status_code == 204
    assert authed.get('/api/me').status_code == 401
    assert authed.get('/api/meta').status_code == 401


def test_cookie_flags(client, env):
    cookie = set_cookie_header(login(client))
    assert 'HttpOnly' in cookie and 'SameSite=Strict' in cookie and 'Secure' not in cookie
    assert 'Expires=' in cookie
    env.setenv('ELM_COOKIE_SECURE', 'true')
    assert 'Secure' in set_cookie_header(login(client))


def _expires_in_hours(cookie):
    from email.utils import parsedate_to_datetime  # pylint: disable=import-outside-toplevel
    raw = next(p.split('=', 1)[1] for p in cookie.split('; ') if p.startswith('Expires='))
    return (parsedate_to_datetime(raw).timestamp() - time.time()) / 3600


def test_session_lifetime_normal_and_remember(client, env):
    assert 11.5 < _expires_in_hours(set_cookie_header(login(client))) <= 12
    assert 29 * 24 < _expires_in_hours(set_cookie_header(login(client, remember=True))) <= 30 * 24
    env.setenv('ELM_SESSION_HOURS', '2')
    assert 1.5 < _expires_in_hours(set_cookie_header(login(client))) <= 2


def test_session_expires_server_side(authed, env):
    real = time.time
    env.setattr(web.time, 'time', lambda: real() + 13 * 3600)
    assert authed.get('/api/me').status_code == 401


def test_remembered_session_survives_a_day(client, env):
    assert login(client, remember=True).status_code == 200
    real = time.time
    env.setattr(web.time, 'time', lambda: real() + 24 * 3600)
    assert client.get('/api/me').status_code == 200
    env.setattr(web.time, 'time', lambda: real() + 31 * 24 * 3600)
    assert client.get('/api/me').status_code == 401


def test_password_change_invalidates_session(authed, env):
    assert authed.get('/api/meta').status_code == 200
    env.setenv('ELM_ADMIN_PASSWORD_HASH', passwords.hash_password('a brand new password'))
    assert authed.get('/api/meta').status_code == 401
    assert authed.get('/api/me').status_code == 401


def test_username_change_and_secret_change_invalidate_session(authed, env):
    env.setenv('ELM_ADMIN_USER', 'boss')
    assert authed.get('/api/me').status_code == 401
    env.setenv('ELM_ADMIN_USER', ADMIN)
    assert authed.get('/api/me').status_code == 200
    env.setenv('ELM_SECRET_KEY', 'cd' * 32)
    assert authed.get('/api/me').status_code == 401


def test_session_fixation_cleared_on_login(client):
    with client.session_transaction() as sess:
        sess['planted'] = 'x'
    assert login(client).status_code == 200
    with client.session_transaction() as sess:
        assert 'planted' not in sess and sess['user'] == ADMIN


def test_forged_cookie_rejected(client):
    client.set_cookie('elmonium_session', 'eyJ1c2VyIjoiYWRtaW4ifQ.forged.sig')
    assert client.get('/api/me').status_code == 401


# ---------------------------------------------------------------- rate limiting


def test_lockout_after_five_failures(client):
    for _ in range(5):
        assert login(client, password='wrong').status_code == 401
    r = login(client)  # even the right password is refused while locked
    assert r.status_code == 429
    assert 890 <= r.json['retry_after'] <= 900 and r.headers['Retry-After'] == str(r.json['retry_after'])
    assert r.json['error'] == 'Too many attempts. Try again in 15 minutes.'
    assert login(client, ip='10.0.0.2').status_code == 200  # other clients are not affected


def test_lockout_expires(client):
    now = [1000.0]
    web._limiter.clock = lambda: now[0]
    for _ in range(5):
        login(client, password='wrong')
    now[0] += 14 * 60
    r = login(client)
    assert r.status_code == 429 and r.json['error'] == 'Too many attempts. Try again in 1 minute.'
    now[0] += 61
    assert login(client).status_code == 200


def test_failures_outside_window_do_not_count(client):
    now = [1000.0]
    web._limiter.clock = lambda: now[0]
    for _ in range(4):
        login(client, password='wrong')
    now[0] += 16 * 60
    for _ in range(4):
        assert login(client, password='wrong').status_code == 401
    assert login(client).status_code == 200


def test_success_resets_failures(client):
    for _ in range(4):
        login(client, password='wrong')
    assert login(client).status_code == 200
    for _ in range(4):
        assert login(client, password='wrong').status_code == 401
    assert login(client).status_code == 200


def test_global_failure_cap(client):
    for i in range(50):
        login(client, password='wrong', ip=f'10.1.{i // 4}.{i % 4}')
    r = login(client, ip='10.9.9.9')
    assert r.status_code == 429 and r.json['retry_after'] > 0


def test_parallel_attempts_cannot_overshoot_the_limit():
    """acquire() reserves the attempt under the lock, so requests that are verifying in parallel all count."""
    lim = web._Limiter(clock=lambda: 1000.0)
    granted = [lim.acquire('10.0.0.7') for _ in range(8)]  # 8 in flight, none finished yet
    assert [w == 0 for w, _ in granted] == [True] * 5 + [False] * 3
    lim2 = web._Limiter(clock=lambda: 1000.0)
    for i in range(60):
        lim2.acquire(f'10.2.{i}.1')
    assert len(lim2.all_fails) == web.GLOBAL_FAILS
    wait, token = lim2.acquire('10.9.9.9')
    assert wait > 0 and token is None


def test_success_gives_back_the_reserved_attempt():
    lim = web._Limiter(clock=lambda: 1000.0)
    wait, token = lim.acquire('10.0.0.8')
    assert wait == 0
    lim.success('10.0.0.8', token)
    assert not lim.all_fails and not lim.fails


# ---------------------------------------------------------------- data export


def _csv(resp):
    assert resp.status_code == 200
    assert resp.headers['Content-Type'].startswith('text/csv')
    assert resp.headers['Content-Disposition'].startswith('attachment;')
    assert resp.headers['Cache-Control'] == 'no-store'
    assert resp.data.startswith(b'\xef\xbb\xbf')  # UTF-8 BOM so Excel shows Cyrillic
    return list(csv.reader(io.StringIO(resp.data.decode('utf-8-sig'))))


def test_export_profiles_csv(authed, demo_db):
    rows = _csv(authed.get('/api/export/profiles.csv'))
    assert rows[0] == list(web.PROFILE_COLUMNS)
    conn = sqlite3.connect(demo_db)
    n = conn.execute('SELECT COUNT(*) FROM profiles').fetchone()[0]
    conn.close()
    assert len(rows) - 1 == n > 0
    assert any(any('\u0400' <= ch <= '\u04ff' for ch in r[1]) for r in rows[1:])  # Cyrillic names survive


def test_export_sessions_csv(authed, demo_db):
    everything = _csv(authed.get('/api/export/sessions.csv?days=all'))
    assert everything[0] == list(web.SESSION_COLUMNS)
    conn = sqlite3.connect(demo_db)
    n = conn.execute('SELECT COUNT(*) FROM sessions').fetchone()[0]
    conn.close()
    assert len(everything) - 1 == n > 0
    assert all(int(r[5]) > 0 for r in everything[1:])
    recent = _csv(authed.get('/api/export/sessions.csv?days=1'))
    assert 1 < len(recent) <= len(everything)
    assert authed.get('/api/export/sessions.csv?days=x').status_code == 400
    assert authed.get('/api/export/sessions.csv?days=0').json['error'] == 'days out of range'


def test_export_csv_neutralises_formulas(authed, demo_db, env, tmp_path):
    db_copy = str(tmp_path / 'formula.sqlite')
    src, dst = sqlite3.connect(demo_db), sqlite3.connect(db_copy)
    src.backup(dst)
    src.close()
    uid = dst.execute('SELECT uid FROM profiles ORDER BY uid LIMIT 1').fetchone()[0]
    dst.execute("UPDATE profiles SET name='=1+1', city='@SUM(A1)', country='-2' WHERE uid=?", (uid, ))
    dst.commit()
    dst.close()
    env.setenv('ELM_DB_PATH', db_copy)
    rows = _csv(authed.get('/api/export/profiles.csv'))
    row = next(r for r in rows[1:] if r[0] == str(uid))
    assert row[1] == "'=1+1" and row[5] == "'@SUM(A1)" and row[6] == "'-2"
    assert row[0].isdigit() and row[7][:1].isdigit()  # numbers and timestamps stay as they are
    sessions = [r for r in _csv(authed.get('/api/export/sessions.csv?days=all'))[1:] if r[0] == str(uid)]
    assert sessions and all(r[1] == "'=1+1" and r[5].isdigit() for r in sessions)
    assert not any(c[:1] in ('=', '+', '-', '@') for r in rows[1:] for c in r)


def test_export_database(authed):
    before = set(glob.glob(os.path.join(tempfile.gettempdir(), 'elmonium-export-*')))
    r = authed.get('/api/export/database')
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'no-store'
    disp = r.headers['Content-Disposition']
    assert disp.startswith('attachment;') and 'elmonium-' in disp and disp.rstrip('"').endswith('.sqlite')
    data = r.data
    r.close()
    assert data.startswith(b'SQLite format 3\x00')
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'copy.sqlite')
        with open(path, 'wb') as f:
            f.write(data)
        conn = sqlite3.connect(path)
        assert conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'ok'").fetchone()[0] > 0
        conn.close()
    assert set(glob.glob(os.path.join(tempfile.gettempdir(), 'elmonium-export-*'))) <= before  # temp copy removed


# ---------------------------------------------------------------- passwords


def test_hash_and_verify():
    h = passwords.hash_password('pässwörд 123')
    parts = h.split('$')
    assert parts[:4] == ['scrypt', '32768', '8', '1'] and len(parts) == 6
    assert passwords.verify_password('pässwörд 123', h)
    assert not passwords.verify_password('pässwörд 124', h)
    assert not passwords.verify_password('', h)
    assert passwords.hash_password('same') != passwords.hash_password('same')  # random salt
    with pytest.raises(ValueError):
        passwords.hash_password('')


@pytest.mark.parametrize('stored', [
    '', None, 'x', 'plaintext-password', 'scrypt$', 'scrypt$a$b$c$d$e', 'bcrypt$32768$8$1$AAAA$AAAA',
    'scrypt$32768$8$1$!!!$AAAA', 'scrypt$32768$8$1$$', 'scrypt$1000$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA',
    'scrypt$1073741824$8$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA', 'scrypt$32768$999$1$AAAAAAAAAAAAAAAAAAAAAA==$AAAA'
])
def test_verify_malformed(stored):
    assert passwords.verify_password('anything', stored) is False


def _cli(*args, stdin=''):
    return subprocess.run([sys.executable, '-m', 'elm_tracker.passwords', *args],
                          input=stdin,
                          capture_output=True,
                          text=True,
                          cwd=ROOT,
                          check=False,
                          timeout=60)


def test_cli_hash_reads_stdin():
    r = _cli('hash', stdin='from stdin pw\n')
    assert r.returncode == 0
    h = r.stdout.strip()
    assert passwords.verify_password('from stdin pw', h)
    assert 'from stdin pw' not in r.stdout + r.stderr
    assert _cli('hash', stdin='').returncode == 2
    assert _cli('hash', stdin='\n').returncode == 2


def test_cli_secret_and_usage():
    r = _cli('secret')
    key = r.stdout.strip()
    assert r.returncode == 0 and len(key) == 64 and int(key, 16) >= 0
    assert _cli('secret').stdout.strip() != key
    assert _cli().returncode == 2
    assert _cli('hash', 'argv-password').returncode == 2  # never accepted on the command line


def test_passwords_module_is_stdlib_only():
    src = open(os.path.join(ROOT, 'elm_tracker', 'passwords.py'), encoding='utf-8').read()
    imports = {line.split()[1].split('.')[0] for line in src.splitlines() if line.startswith(('import ', 'from '))}
    assert imports <= {'base64', 'binascii', 'hashlib', 'hmac', 'secrets', 'sys'}


def test_export_temp_file_removed_even_if_never_sent(tmp_path):
    path = tmp_path / 'copy.sqlite'
    path.write_bytes(b'data')
    web._TempFileStream(str(path)).close()  # client went away before the first chunk
    assert not path.exists()
