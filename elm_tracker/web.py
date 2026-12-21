"""Web dashboard: JSON API + static single-page app. Run: ``python -m elm_tracker.web`` (port 8080).

Login: the single-page app shows a sign-in form and posts to ``/api/login``; the server answers with a signed,
HttpOnly, SameSite=Strict session cookie. The admin account comes from .env: ELM_ADMIN_USER (default admin) and
ELM_ADMIN_PASSWORD_HASH (scrypt, see ``elm_tracker.passwords``; set it with ``sudo elmctl admin-password``);
ELM_SECRET_KEY signs the cookies. Without the hash or the key every /api/* request gets 503 and ``main()`` refuses
to start (fail closed), unless ELM_WEB_ALLOW_NO_AUTH=1 is set explicitly (local demo only: no login at all).
Serve only on your home network / Tailscale.

All endpoints read the incrementally maintained aggregates (run_counts, sessions, uid_hours), never the full
sightings history, so they stay fast after years of data. Results are cached per data_version (bumped by
every finished run), so a cache entry can never outlive the data it was computed from.
"""
import csv
import hashlib
import hmac
import io
import math
import os
import sqlite3
import tempfile
import threading
import time
from collections import OrderedDict, defaultdict, deque
from datetime import datetime, timedelta, timezone

from dotenv import dotenv_values, load_dotenv
from flask import Flask, abort, g, jsonify, request, send_from_directory, session
from flask.sessions import SecureCookieSessionInterface
from itsdangerous import URLSafeTimedSerializer
from werkzeug.exceptions import HTTPException

from . import db
from .passwords import verify_password
from .report import snapshot_interval_minutes
from .scraper import normalize_site_url

load_dotenv()  # also when served by another WSGI runner (waitress-serve, flask run): auth must never fail open

STATIC = os.path.join(os.path.dirname(__file__), 'web_static')
MAX_POINTS = 600
PAGE_SIZE = 50
CACHE_SIZE = 16

SESSION_COOKIE = 'elmonium_session'
CSRF_HEADER, CSRF_VALUE = 'X-Requested-With', 'elmonium'
REMEMBER = timedelta(days=30)
DEFAULT_SESSION_HOURS = 12
LOCK_FAILS = 5  # failed logins per client IP within LOCK_WINDOW -> locked out for LOCK_WINDOW
GLOBAL_FAILS = 50  # failed logins from all clients within LOCK_WINDOW -> nobody can log in until the window passes
LOCK_WINDOW = 15 * 60
NOT_CONFIGURED = 'Admin login not configured: run sudo elmctl admin-password'
DEMO_USER = 'demo'
PUBLIC_API = ('/api/login', '/api/logout', '/api/me')

app = Flask(__name__, static_folder=None)
app.config.update(
    SESSION_COOKIE_NAME=SESSION_COOKIE,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Strict',
    SESSION_REFRESH_EACH_REQUEST=False,
    PERMANENT_SESSION_LIFETIME=REMEMBER,  # upper bound for the signature age; the real limit is checked per session
    MAX_CONTENT_LENGTH=64 * 1024,
)


def _db_path():
    return os.environ.get('ELM_DB_PATH', 'data/elm.sqlite')


def _conn():
    if 'conn' not in g:
        g.conn = db.connect(_db_path())
        g.conn.row_factory = sqlite3.Row
    return g.conn


@app.teardown_appcontext
def _close(_exc):
    conn = g.pop('conn', None)
    if conn is not None:
        conn.close()


# ---------------------------------------------------------------- settings (read per request: tests and restarts)


def _env(name, default=''):
    return (os.environ.get(name) or default).strip().strip("'\"")


def _truthy(name):
    return _env(name).lower() in ('1', 'true', 'yes', 'on')


def _admin_user():
    return _env('ELM_ADMIN_USER', 'admin') or 'admin'


def _configured():
    """Admin login is usable only with both the password hash and the cookie-signing key."""
    return bool(_env('ELM_ADMIN_PASSWORD_HASH') and _env('ELM_SECRET_KEY'))


def _no_auth_allowed():
    return _truthy('ELM_WEB_ALLOW_NO_AUTH')


def _open_mode():
    """Demo mode: no admin login configured and ELM_WEB_ALLOW_NO_AUTH=1 -> no login at all."""
    return not _configured() and _no_auth_allowed()


def _session_lifetime(remember):
    if remember:
        return REMEMBER
    try:
        hours = float(_env('ELM_SESSION_HOURS') or DEFAULT_SESSION_HOURS)
    except ValueError:
        hours = DEFAULT_SESSION_HOURS
    if not 0 < hours <= REMEMBER.total_seconds() / 3600:
        hours = DEFAULT_SESSION_HOURS
    return timedelta(hours=hours)


def _fingerprint(pw_hash):
    """Short digest of the admin password hash: a changed password invalidates every existing session."""
    return hashlib.sha256(pw_hash.encode('utf-8')).hexdigest()[:16]


def site_url():
    """ELM_SITE_URL cleaned like the collector does (section base with trailing '/'), or None when not configured."""
    return normalize_site_url(_env('ELM_SITE_URL') or '') or None


# ---------------------------------------------------------------- session cookie


class _SessionInterface(SecureCookieSessionInterface):
    """Signed-cookie sessions keyed by ELM_SECRET_KEY (read per request); lifetime depends on "keep me signed in"."""

    def get_signing_serializer(self, app):  # pylint: disable=redefined-outer-name
        key = _env('ELM_SECRET_KEY')
        if not key:
            return None
        return URLSafeTimedSerializer(key,
                                      salt=self.salt,
                                      serializer=self.serializer,
                                      signer_kwargs={
                                          'key_derivation': self.key_derivation,
                                          'digest_method': self.digest_method
                                      })

    def get_cookie_secure(self, app):  # pylint: disable=redefined-outer-name
        return _truthy('ELM_COOKIE_SECURE')

    def get_expiration_time(self, app, session):  # pylint: disable=redefined-outer-name
        if not session.permanent:
            return None
        return datetime.now(timezone.utc) + _session_lifetime(session.get('remember'))


app.session_interface = _SessionInterface()


def current_user():
    """The signed-in admin's name, or None. Checks age, username and password fingerprint on every request."""
    if _open_mode():
        return DEMO_USER
    if not _configured():
        return None
    user, iat, fp = session.get('user'), session.get('iat'), session.get('fp')
    if not isinstance(user, str) or not isinstance(iat, (int, float)) or not isinstance(fp, str):
        return None
    admin = _admin_user()
    if not hmac.compare_digest(user.encode('utf-8'), admin.encode('utf-8')):
        return None
    if not hmac.compare_digest(fp, _fingerprint(_env('ELM_ADMIN_PASSWORD_HASH'))):
        return None
    age = time.time() - iat
    if age < -300 or age > _session_lifetime(session.get('remember')).total_seconds():
        return None
    return user


# ---------------------------------------------------------------- login rate limiting (in memory, per client IP)


class _Limiter:
    """LOCK_FAILS failures from one IP within LOCK_WINDOW lock that IP out for LOCK_WINDOW; GLOBAL_FAILS failures
    from everyone within LOCK_WINDOW block all logins until the oldest one ages out. Thread-safe."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock = clock, threading.Lock()
        self.fails, self.locked, self.all_fails = {}, {}, deque()

    def reset(self):
        """Forget everything (tests)."""
        with self.lock:
            self.fails.clear()
            self.locked.clear()
            self.all_fails.clear()

    def _prune(self, now):
        cutoff = now - LOCK_WINDOW
        while self.all_fails and self.all_fails[0] <= cutoff:
            self.all_fails.popleft()
        for ip in [ip for ip, until in self.locked.items() if until <= now]:
            del self.locked[ip]
        for ip in list(self.fails):
            q = self.fails[ip]
            while q and q[0] <= cutoff:
                q.popleft()
            if not q:
                del self.fails[ip]

    def _wait(self, ip, now):
        until = self.locked.get(ip)
        if until and until > now:
            return until - now
        if len(self.all_fails) >= GLOBAL_FAILS:
            return self.all_fails[0] + LOCK_WINDOW - now
        return 0

    def blocked(self, ip):
        """Seconds this client must wait before trying again (0 = may try now)."""
        with self.lock:
            now = self.clock()
            self._prune(now)
            return self._wait(ip, now)

    def _record(self, ip, now):
        q = self.fails.setdefault(ip, deque())
        q.append(now)
        self.all_fails.append(now)
        if len(q) >= LOCK_FAILS:
            self.locked[ip] = now + LOCK_WINDOW
            del self.fails[ip]

    def acquire(self, ip):
        """Atomically check the limits and reserve one attempt (counted as a failure until success() says otherwise).

        Returns (wait, token): wait > 0 means refused (token None); otherwise pass token to success() if the login
        succeeds. Reserving before the slow password check stops parallel requests from overshooting the limits."""
        with self.lock:
            now = self.clock()
            self._prune(now)
            wait = self._wait(ip, now)
            if wait:
                return wait, None
            self._record(ip, now)
            return 0, now

    def fail(self, ip):
        """Record a failed attempt; returns the wait in seconds now in force for this client (0 = none)."""
        with self.lock:
            now = self.clock()
            self._prune(now)
            self._record(ip, now)
            return self._wait(ip, now)

    def success(self, ip, token=None):
        """A successful login clears this client's failure count (and gives back the attempt reserved by acquire)."""
        with self.lock:
            self.fails.pop(ip, None)
            self.locked.pop(ip, None)
            if token is not None:
                try:
                    self.all_fails.remove(token)
                except ValueError:
                    pass  # already aged out


_limiter = _Limiter()


def _too_many(wait):
    wait = max(1, math.ceil(wait))
    minutes = max(1, math.ceil(wait / 60))
    resp = jsonify(error=f'Too many attempts. Try again in {minutes} minute{"s" if minutes != 1 else ""}.',
                   retry_after=wait)
    resp.status_code = 429
    resp.headers['Retry-After'] = str(wait)
    return resp


# ---------------------------------------------------------------- request guard (fail closed)


def _json_error(status, message):
    resp = jsonify(error=message)
    resp.status_code = status
    return resp


@app.before_request
def _guard():
    """Every /api/* route needs a valid session, except login/logout/me. /, /static/* and /healthz are public."""
    if not request.path.startswith('/api/'):
        return None
    if _open_mode():
        return None
    if not _configured():
        return _json_error(503, NOT_CONFIGURED)
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        return _json_error(400, f'missing {CSRF_HEADER} header')
    if request.path in PUBLIC_API:
        return None
    if current_user() is None:
        return _json_error(401, 'login required')
    return None


@app.after_request
def _headers(resp):
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['X-Frame-Options'] = 'DENY'
    resp.headers['Content-Security-Policy'] = ("default-src 'self'; img-src 'self' data:; style-src 'self'; "
                                               "script-src 'self'; frame-ancestors 'none'; form-action 'self'; "
                                               "base-uri 'none'")
    if request.path.startswith('/api/') or request.path == '/healthz':
        resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.errorhandler(HTTPException)
def _http_error(exc):
    """JSON errors for the API ({"error": "..."}), Flask's default pages elsewhere."""
    if request.path.startswith('/api/'):
        return _json_error(exc.code or 500, exc.description or exc.name)
    return exc


# ---------------------------------------------------------------- auth endpoints


@app.get('/healthz')
def healthz():
    """Liveness probe for elmctl doctor and the setup wizard. Public, contains no data."""
    return jsonify(ok=True)


@app.post('/api/login')
def api_login():
    """JSON {"username", "password", "remember"} -> session cookie. Rate limited per client IP."""
    if not request.is_json:
        return _json_error(400, 'expected application/json')
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json_error(400, 'expected a JSON object')
    if _open_mode():
        return jsonify(user=DEMO_USER)
    username, password = data.get('username'), data.get('password')
    username = username.strip() if isinstance(username, str) else ''
    password = password if isinstance(password, str) and len(password) <= 1024 else ''
    ip = request.remote_addr or '?'
    wait, token = _limiter.acquire(ip)  # reserves the attempt before the slow verify (no parallel overshoot)
    if wait:
        return _too_many(wait)
    admin, pw_hash = _admin_user(), _env('ELM_ADMIN_PASSWORD_HASH')
    pw_ok = verify_password(password, pw_hash)  # always runs, also for an unknown user (no timing oracle)
    user_ok = hmac.compare_digest(username.encode('utf-8'), admin.encode('utf-8'))
    if not (pw_ok and user_ok):
        return _json_error(401, 'Wrong username or password')  # already counted by acquire()
    _limiter.success(ip, token)
    session.clear()  # no session fixation: start from an empty session
    session.permanent = True
    session.update(user=admin, iat=int(time.time()), fp=_fingerprint(pw_hash), remember=data.get('remember') is True)
    return jsonify(user=admin)


@app.post('/api/logout')
def api_logout():
    """Drop the session cookie."""
    if not _open_mode():
        session.clear()
    return '', 204


@app.get('/api/me')
def api_me():
    """Who is signed in (200) or 401."""
    user = current_user()
    if user is None:
        return _json_error(401, 'login required')
    return jsonify(user=user)


# ---------------------------------------------------------------- params


def _int_arg(name, lo=None, hi=None):
    raw = request.args.get(name)
    if raw in (None, ''):
        return None
    try:
        v = int(raw)
    except ValueError:
        abort(400, f'{name} must be an integer')
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        abort(400, f'{name} out of range')
    return v


def _filters():
    """Common query params: days (None = all), gender (M/F/None), country (None = all)."""
    raw = request.args.get('days', '30')
    if raw in ('', 'all'):
        days = None
    else:
        try:
            days = int(raw)
        except ValueError:
            abort(400, 'days must be an integer or "all"')
        if not 1 <= days <= 3650:
            abort(400, 'days out of range')
    gender = request.args.get('gender') or None
    if gender not in (None, 'M', 'F'):
        abort(400, 'gender must be M or F')
    country = request.args.get('country') or None
    # rounded to the hour so cache entries are shared by requests within the same hour
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:00:00+00:00') if days else None
    return days, since, gender, country


# ---------------------------------------------------------------- cache: LRU, keyed by data_version, single-flight


class _Cache:
    """Small thread-safe LRU. Concurrent misses for the same key wait for one build instead of all computing."""

    def __init__(self, size):
        self.size, self.lock, self.items, self.building = size, threading.Lock(), OrderedDict(), {}

    def get(self, key, build):
        """Return the cached value for key, building it at most once at a time."""
        with self.lock:
            if key in self.items:
                self.items.move_to_end(key)
                return self.items[key]
            ev = self.building.get(key)
            owner = ev is None
            if owner:
                ev = self.building[key] = threading.Event()
        if not owner:
            ev.wait(120)
            with self.lock:
                if key in self.items:
                    return self.items[key]
            return build()  # the owner failed: compute ourselves
        try:
            val = build()
            with self.lock:
                self.items[key] = val
                while len(self.items) > self.size:
                    self.items.popitem(last=False)
            return val
        finally:
            with self.lock:
                self.building.pop(key, None)
            ev.set()


_cache = _Cache(CACHE_SIZE)


def cached(name, *args):
    """``cached(name, args...)(builder)`` - memoize builder() for the current data_version."""

    def run(build):
        return _cache.get((name, db.data_version(_conn())) + args, build)

    return run


# ---------------------------------------------------------------- queries


def _ok_runs(conn, since):
    sql = "SELECT id, started_at, local_hour, local_dow FROM runs WHERE status='ok'"
    params = []
    if since:
        sql += ' AND started_at >= ?'
        params.append(since)
    return conn.execute(sql + ' ORDER BY started_at', params).fetchall()


def _interval(conn, since):
    return cached('interval', since)(lambda: snapshot_interval_minutes(conn, since))


def _session_minutes_sql(interval):
    """Estimated session length: last - first snapshot + one interval (seen N times ~ online N intervals)."""
    return f'((julianday(s.end_at) - julianday(s.start_at)) * 1440.0 + {float(interval)})'


def _cell_totals(conn, since):
    """Successful snapshots per (weekday, hour) in the window - the denominator of 'share of time online'."""
    tot = [[0] * 24 for _ in range(7)]
    for r in _ok_runs(conn, since):
        tot[r['local_dow']][r['local_hour']] += 1
    return tot


# ---------------------------------------------------------------- API


def _control_settings():
    """Pause switch + interval, read fresh from .env so `elmctl pause` shows up without restarting the dashboard."""
    vals = {**os.environ, **{k: v for k, v in dotenv_values('.env').items() if v is not None}}
    paused = str(vals.get('ELM_PAUSED', '')).strip().strip("'\"").lower() in ('1', 'true', 'yes', 'on')
    try:
        interval = int(str(vals.get('ELM_INTERVAL_MINUTES') or 60).strip().strip("'\""))
    except ValueError:
        interval = 60
    return {'paused': paused, 'interval_minutes': interval}


@app.get('/api/meta')
def api_meta():
    """Filter options, data range, pause switch and interval."""
    conn = _conn()

    def build():
        countries = [
            dict(name=r[0], n=r[1]) for r in conn.execute(
                "SELECT country, COUNT(*) FROM profiles WHERE country != '' GROUP BY country ORDER BY 2 DESC")
        ]
        rng = conn.execute("SELECT MIN(started_at), MAX(started_at), COUNT(*) FROM runs WHERE status='ok'").fetchone()
        return dict(countries=countries, first=rng[0], last=rng[1], ok_runs=rng[2])

    return jsonify(**cached('meta')(build),
                   tz=os.environ.get('ELM_TIMEZONE', 'Europe/Sofia'),
                   user=current_user(),
                   site_configured=site_url() is not None,
                   **_control_settings())


@app.get('/api/overview')
def api_overview():
    """KPIs, online-over-time per gender, weekday x hour heatmap, collection health."""
    _, since, gender, country = _filters()
    conn = _conn()

    def build():
        runs = _ok_runs(conn, since)
        on, params = '', []
        if gender:
            on += ' AND rc.gender = ?'
            params.append(gender)
        if country:
            on += ' AND rc.country = ?'
            params.append(country)
        sql = ('SELECT r.id, rc.gender, SUM(rc.n) FROM runs r JOIN run_counts rc ON rc.run_id = r.id' + on +
               " WHERE r.status = 'ok'" + (' AND r.started_at >= ?' if since else '') + ' GROUP BY r.id, rc.gender')
        counts = defaultdict(lambda: {'M': 0, 'F': 0, '?': 0})
        for run_id, gnd, n in conn.execute(sql, params + ([since] if since else [])):
            counts[run_id][gnd] += n
        points = [
            dict(t=r['started_at'], M=counts[r['id']]['M'], F=counts[r['id']]['F'], total=sum(counts[r['id']].values()))
            for r in runs
        ]
        cell_sum, cell_n = defaultdict(float), defaultdict(int)
        for r, p in zip(runs, points):
            cell_sum[(r['local_dow'], r['local_hour'])] += p['total']
            cell_n[(r['local_dow'], r['local_hour'])] += 1
        heat = [[round(cell_sum[(d, h)] / cell_n[(d, h)], 1) if cell_n[(d, h)] else None for h in range(24)]
                for d in range(7)]
        where, wparams = '', []
        if gender:
            where += ' AND p.gender = ?'
            wparams.append(gender)
        if country:
            where += ' AND p.country = ?'
            wparams.append(country)
        tracked = conn.execute(
            'SELECT COUNT(DISTINCT s.uid) FROM sessions s JOIN profiles p ON p.uid = s.uid WHERE 1=1' +
            (' AND s.end_at >= ?' if since else '') + where, ([since] if since else []) + wparams).fetchone()[0]
        status_sql = 'SELECT status, COUNT(*) FROM runs' + (' WHERE started_at >= ?' if since else '') + ' GROUP BY 1'
        health = dict(conn.execute(status_sql, [since] if since else []).fetchall())
        last_run = conn.execute('SELECT started_at, status, error FROM runs ORDER BY id DESC LIMIT 1').fetchone()
        peak = max(points, key=lambda p: p['total']) if points else None
        return dict(
            kpi=dict(online_now=points[-1]['total'] if points else None,
                     online_now_at=points[-1]['t'] if points else None,
                     avg_online=round(sum(p['total'] for p in points) / len(points)) if points else None,
                     peak=peak['total'] if peak else None,
                     peak_at=peak['t'] if peak else None,
                     tracked=tracked,
                     interval_min=round(_interval(conn, since))),
            series=_downsample(points),
            heatmap=heat,
            health=health,
            last_run=dict(last_run) if last_run else None,
        )

    return jsonify(cached('overview', since, gender, country)(build))


def _downsample(points):
    """Average consecutive snapshots into <= MAX_POINTS buckets (keeps long ranges fast and readable)."""
    if len(points) <= MAX_POINTS:
        return points
    size = math.ceil(len(points) / MAX_POINTS)
    out = []
    for i in range(0, len(points), size):
        chunk = points[i:i + size]
        out.append(dict(t=chunk[len(chunk) // 2]['t'], **{
            k: round(sum(p[k] for p in chunk) / len(chunk), 1)
            for k in ('M', 'F', 'total')
        }))
    return out


SORTS = {  # name -> (key, reverse)
    'online': (lambda r: r['total_min'], True),
    'sessions': (lambda r: r['sessions'], True),
    'recent': (lambda r: r['last_seen'], True),
    'age': (lambda r: (r['age'] is None, r['age'] or 0), False),
    'name': (lambda r: (r['name'] or '').casefold(), False),
}


def _people_rows(conn, since, gender, country):
    """Per-profile aggregates for the window (cached; text filters, sorting and paging run per request)."""

    def build():
        interval = _interval(conn, since)
        where, params = '', []
        if since:
            where += ' AND s.end_at >= ?'
            params.append(since)
        if gender:
            where += ' AND p.gender = ?'
            params.append(gender)
        if country:
            where += ' AND p.country = ?'
            params.append(country)
        sql = (f'SELECT p.*, COUNT(*) AS n_sessions, SUM({_session_minutes_sql(interval)}) AS total_min, '
               'MAX(s.end_at) AS last_end FROM sessions s JOIN profiles p ON p.uid = s.uid WHERE 1=1' + where +
               ' GROUP BY s.uid')
        hours = defaultdict(list)  # typical hours, all-time, from uid_hours (small table)
        for uid, hour, _ in conn.execute(
                'SELECT uid, local_hour, SUM(n) FROM uid_hours GROUP BY uid, local_hour ORDER BY uid, 3 DESC'):
            if len(hours[uid]) < 3:
                hours[uid].append(hour)
        rows = []
        for p in conn.execute(sql, params):
            total = p['total_min'] or 0
            rows.append(
                dict(uid=p['uid'],
                     name=p['name'] or '',
                     age=p['age'],
                     gender=p['gender'],
                     seeking=p['seeking'],
                     city=p['city'] or '',
                     country=p['country'] or '',
                     sessions=p['n_sessions'],
                     total_min=round(total),
                     avg_min=round(total / p['n_sessions']),
                     last_seen=p['last_end'],
                     top_hours=hours.get(p['uid'], [])))
        return rows

    return cached('people', since, gender, country)(build)


@app.get('/api/people')
def api_people():
    """Search profiles. q matches name, city or uid (case-insensitive, Cyrillic-aware)."""
    _, since, gender, country = _filters()
    q = (request.args.get('q') or '').strip().casefold()
    city = (request.args.get('city') or '').strip().casefold()
    age_min = _int_arg('age_min', 0, 150)
    age_max = _int_arg('age_max', 0, 150)
    seeking = request.args.get('seeking') or None
    if seeking not in (None, 'M', 'F'):
        abort(400, 'seeking must be M or F')
    sort = request.args.get('sort', 'online')
    if sort not in SORTS:
        abort(400, 'bad sort')
    page = _int_arg('page', 1) or 1
    rows = []
    for r in _people_rows(_conn(), since, gender, country):
        if q and q not in r['name'].casefold() and q not in r['city'].casefold() and q != str(r['uid']):
            continue
        if city and city not in r['city'].casefold():
            continue
        if age_min is not None and (r['age'] is None or r['age'] < age_min):
            continue
        if age_max is not None and (r['age'] is None or r['age'] > age_max):
            continue
        if seeking and r['seeking'] != seeking:
            continue
        rows.append(r)
    key, reverse = SORTS[sort]
    rows.sort(key=key, reverse=reverse)
    start = (page - 1) * PAGE_SIZE
    return jsonify(total=len(rows), page=page, page_size=PAGE_SIZE, rows=rows[start:start + PAGE_SIZE])


@app.get('/api/profile/<int:uid>')
def api_profile(uid):
    """One profile: KPIs, weekday x hour presence share, sessions. Reads only this profile's rows (indexed)."""
    _, since, _, _ = _filters()
    conn = _conn()
    p = conn.execute('SELECT * FROM profiles WHERE uid = ?', (uid, )).fetchone()
    if not p:
        abort(404)
    base = site_url()
    interval = _interval(conn, since)
    cell_total = cached('cells', since)(lambda: _cell_totals(conn, since))
    seen = [[0] * 24 for _ in range(7)]
    sql = ('SELECT r.local_dow, r.local_hour, COUNT(*) FROM sightings s JOIN runs r ON r.id = s.run_id '
           "WHERE s.uid = ? AND r.status = 'ok'" + (' AND r.started_at >= ?' if since else '') + ' GROUP BY 1, 2')
    for d, h, n in conn.execute(sql, [uid] + ([since] if since else [])):
        seen[d][h] = n
    heat = [[round(seen[d][h] / cell_total[d][h], 3) if cell_total[d][h] else None for h in range(24)]
            for d in range(7)]
    ss = conn.execute(
        f'SELECT s.start_at, s.end_at, s.snapshots, {_session_minutes_sql(interval)} AS est FROM sessions s '
        'WHERE s.uid = ?' + (' AND s.end_at >= ?' if since else '') + ' ORDER BY s.start_at',
        [uid] + ([since] if since else [])).fetchall()
    total = sum(s['est'] for s in ss)
    per_hour = [sum(seen[d][h] for d in range(7)) for h in range(24)]
    top = [h for h in sorted(range(24), key=lambda h: -per_hour[h]) if per_hour[h]][:3]
    return jsonify(
        profile=dict(p, url=f'{base}screen/profile&uid={uid}' if base else None),
        kpi=dict(sessions=len(ss),
                 total_min=round(total),
                 avg_min=round(total / len(ss)) if ss else None,
                 longest_min=round(max((s['est'] for s in ss), default=0)),
                 days_seen=len({s['start_at'][:10] for s in ss}),
                 top_hours=top),
        heatmap=heat,
        heatmap_seen=seen,
        heatmap_total=cell_total,
        sessions=[dict(start=s['start_at'], end=s['end_at'], snapshots=s['snapshots'], est_min=round(s['est']))
                  for s in ss],
        interval_min=round(interval),
    )


# ---------------------------------------------------------------- data export (login required, see _guard)

PROFILE_COLUMNS = ('uid', 'name', 'age', 'gender', 'seeking', 'city', 'country', 'first_seen', 'last_seen')
SESSION_COLUMNS = ('uid', 'name', 'start_at', 'end_at', 'snapshots', 'est_minutes')


def _export_days():
    raw = request.args.get('days', '30')
    if raw in ('', 'all'):
        return None
    try:
        days = int(raw)
    except ValueError:
        abort(400, 'days must be an integer or "all"')
    if not 1 <= days <= 3650:
        abort(400, 'days out of range')
    return days


def _attachment(resp, filename):
    resp.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    resp.headers['Cache-Control'] = 'no-store'
    return resp


_FORMULA_START = ('=', '+', '-', '@', '\t', '\r')


def _csv_cell(v):
    """Neutralise spreadsheet formulas: text from Elmonium starting with = + - @ TAB or CR gets a leading
    apostrophe, so Excel shows it as text instead of running it. Numbers and None are left as they are."""
    if v is None:
        return ''
    if isinstance(v, str) and v.startswith(_FORMULA_START):
        return "'" + v
    return v


def _csv_response(header, sql, params, filename, convert=None):
    """Stream a query as UTF-8 CSV with a BOM (so Excel shows Cyrillic correctly).

    The generator opens its own connection: the request's connection is closed at teardown, possibly before the
    body has been sent."""
    path = _db_path()

    def generate():
        conn = db.connect(path)
        try:
            buf = io.StringIO()
            out = csv.writer(buf, lineterminator='\r\n')
            buf.write('\ufeff')
            out.writerow(header)
            for i, row in enumerate(conn.execute(sql, params), 1):
                row = convert(row) if convert else row
                out.writerow([_csv_cell(v) for v in row])
                if i % 500 == 0:
                    yield buf.getvalue().encode('utf-8')
                    buf.seek(0)
                    buf.truncate()
            yield buf.getvalue().encode('utf-8')
        finally:
            conn.close()

    resp = app.response_class(generate(), mimetype='text/csv')
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    return _attachment(resp, filename)


def _today():
    return datetime.now().strftime('%Y-%m-%d')


@app.get('/api/export/profiles.csv')
def export_profiles():
    """Every known profile (latest data), one row each."""
    sql = f'SELECT {", ".join(PROFILE_COLUMNS)} FROM profiles ORDER BY uid'
    return _csv_response(PROFILE_COLUMNS, sql, [], f'elmonium-profiles-{_today()}.csv')


@app.get('/api/export/sessions.csv')
def export_sessions():
    """Online sessions (first/last snapshot, UTC) with the estimated length; ?days=N (default 30) or all."""
    days = _export_days()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%S+00:00') if days else None
    interval = _interval(_conn(), since)
    sql = (f'SELECT s.uid, p.name, s.start_at, s.end_at, s.snapshots, ROUND({_session_minutes_sql(interval)}) '
           'FROM sessions s JOIN profiles p ON p.uid = s.uid' + (' WHERE s.end_at >= ?' if since else '') +
           ' ORDER BY s.start_at, s.uid')
    period = f'{days}d' if days else 'all'
    return _csv_response(SESSION_COLUMNS,
                         sql, [since] if since else [],
                         f'elmonium-sessions-{period}-{_today()}.csv',
                         convert=lambda r: r[:5] + (None if r[5] is None else int(r[5]), ))


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


class _TempFileStream:
    """WSGI body that streams a temporary file and deletes it in close() (called by the server when the response
    is finished or aborted, even if iteration never started). On Linux the file is unlinked right after opening,
    so not even a crash can leave a copy of the personal data behind."""

    def __init__(self, path):
        self.path, self.f = path, open(path, 'rb')  # pylint: disable=consider-using-with
        if os.name != 'nt':
            _remove_quietly(path)

    def __iter__(self):
        while chunk := self.f.read(256 * 1024):
            yield chunk

    def close(self):
        """Close and delete the file."""
        self.f.close()
        _remove_quietly(self.path)


@app.get('/api/export/database')
def export_database():
    """A consistent copy of the whole SQLite database (sqlite3 backup API), deleted once it has been sent."""
    fd, tmp = tempfile.mkstemp(prefix='elmonium-export-', suffix='.sqlite')
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp)
        try:
            _conn().backup(dst)
        finally:
            dst.close()
        size = os.path.getsize(tmp)
        body = _TempFileStream(tmp)
    except BaseException:
        _remove_quietly(tmp)
        raise
    resp = app.response_class(body, mimetype='application/vnd.sqlite3', direct_passthrough=True)
    resp.headers['Content-Length'] = str(size)
    return _attachment(resp, f'elmonium-{_today()}.sqlite')


# ---------------------------------------------------------------- static


@app.get('/')
def index():
    """Single-page app shell."""
    return send_from_directory(STATIC, 'index.html')


@app.get('/static/<path:name>')
def static_files(name):
    """JS/CSS assets (send_from_directory rejects paths outside STATIC)."""
    return send_from_directory(STATIC, name)


def main():
    """Serve with waitress (production WSGI server). Refuses to start without the admin login configured."""
    from waitress import serve  # pylint: disable=import-outside-toplevel
    host = os.environ.get('ELM_WEB_HOST', '0.0.0.0')
    port = int(os.environ.get('ELM_WEB_PORT', '8080'))
    if not _configured():
        if not _no_auth_allowed():
            raise SystemExit('ELM_ADMIN_PASSWORD_HASH / ELM_SECRET_KEY not set in .env - refusing to serve personal '
                             'data without a login. Run: sudo elmctl admin-password '
                             '(ELM_WEB_ALLOW_NO_AUTH=1 only for a local demo)')
        print('WARNING: running WITHOUT a login (ELM_WEB_ALLOW_NO_AUTH=1) - local demo only')
    elif _no_auth_allowed():
        print('note: ELM_WEB_ALLOW_NO_AUTH is ignored because the admin login is configured')
    print(f'Elmonium dashboard on http://{host}:{port}')
    serve(app, host=host, port=port, threads=4)


if __name__ == '__main__':
    main()
