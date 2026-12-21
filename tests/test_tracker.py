"""Tests use synthetic HTML that mirrors Elmonium's markup (no real profile data)."""
# pylint: disable=missing-function-docstring,redefined-outer-name,protected-access
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from elm_tracker import db, report, scraper
from elm_tracker.parser import Profile, extract_form, has_next_page, is_logged_in, parse_online_list

SITE = 'https://site.example/section/'
LOGOUT = '<a href="https://site.example/section/common/logout">Изход</a>'


def card(uid, name, age, gender='Жена', seeking='Мъж', city='София', country='България', online=True):
    seek = f'<div><b>Търси:</b> {seeking}</div>' if seeking else ''
    status = 'online' if online else 'offline'
    return f'''<div class="listSmall"><div class="container">
      <div class="top"><div class="left">
        <a href="https://site.example/section/screen/profile&uid={uid}" title="{name.split()[0]}">
          <div class="vip"></div>{name}, {age} г.</a></div>
        <div class="right"><div class="onlinestatus {status}">x</div></div></div>
      <div class="middle">
        <a href="https://site.example/section/screen/profile&uid={uid}" title="{name}" class="thumbnail"></a>
        <div class="info"><div><b>Пол:</b> {gender}</div>{seek}
          <div class="title"><b>Заглавие:</b><a href="#"></a></div>
          <div><b>Град:</b> {city}</div><div><b>Държава:</b> {country}</div></div></div></div></div>'''


FILTER_FORM = '''<form method="post" id="filterForm">
  <select name="selCountry"><option value="">Държава</option><option value="21">България</option></select>
  <select name="selGender"><option value="">Пол</option><option value="1">Мъж</option>
     <option value="2" selected="selected">Жена</option></select>
  <select name="selSort"><option value="">-</option><option value="accessedDesc" selected="selected">x</option></select>
  <select name="selListType"><option value="1" selected="selected">Профили</option><option value="2">G</option></select>
  <input type="checkbox" name="selPhoto[]" value="1">
  <input type="submit" name="filterSubmit" value="Филтър">
  <input type="hidden" name="token_filter" value="tok123"></form>'''

SIDEBAR = '''<div class="columnRight"><div class="listGalleryContainer"><div class="listGallery">
  <a href="https://site.example/section/screen/profile&uid=999" title="Side"></a>
  <div class="onlinestatus online"></div></div></div></div>'''


def page(cards, page_no=1, has_next=False, logged_in=True):
    nxt = (f'<a href="https://site.example/section/screen/online&page={page_no + 1}" class="next">&gt;&gt;</a>'
           if has_next else '')
    prev = (f'<a href="https://site.example/section/screen/online&page={page_no - 1}" class="prev">&lt;</a>'
            if page_no > 1 else '')
    return (f'<html><head><link rel="canonical" href="https://site.example/section/screen/online&page='
            f'{page_no + 1}"></head><body>{LOGOUT if logged_in else ""}<div class="columnCenter">{FILTER_FORM}'
            f'<div class="listSmallContainer">{"".join(cards)}</div>{prev}{nxt}</div>{SIDEBAR}</body></html>')


# ---------------------------------------------------------------- parser


def test_parse_online_list_fields_and_sidebar_ignored():
    html = page([
        card(1, 'Mihaela Loredana', 29, city='Brașov', country='Румъния', seeking=None),
        card(2, 'Палав Пич', 41, gender='Мъж', seeking='Жена'),
        card(3, 'Ани', 35, online=False),
        card(1, 'Mihaela Loredana', 29, city='Brașov', country='Румъния', seeking=None),  # duplicate
    ])
    got = {p.uid: p for p in parse_online_list(html)}
    assert set(got) == {1, 2, 3}  # 999 (sidebar) excluded, duplicate collapsed
    assert got[1] == Profile(1, 'Mihaela Loredana', 29, 'F', None, 'Brașov', 'Румъния', True)
    assert got[2].gender == 'M' and got[2].seeking == 'F' and got[2].age == 41
    assert got[3].online is False


def test_parse_online_list_no_container():
    assert parse_online_list('<html><body>nothing</body></html>') == []


def test_has_next_page_ignores_canonical_and_prev():
    assert has_next_page(page([], 1, has_next=True), 1)
    assert not has_next_page(page([], 1, has_next=False), 1)  # canonical <link> to page 2 must not count
    assert not has_next_page(page([], 10, has_next=False), 10)  # prev link to page 9 must not count


def test_extract_form_mimics_browser():
    action, fields = extract_form(page([]), 'token_filter')
    assert action == ''  # no action attribute -> caller posts to the current page
    assert fields == {
        'selCountry': '',
        'selGender': '2',
        'selSort': 'accessedDesc',
        'selListType': '1',
        'filterSubmit': 'Филтър',
        'token_filter': 'tok123'
    }  # unchecked checkbox omitted
    assert extract_form('<html></html>', 'token_filter') == (None, {})


def test_extract_form_button_and_action():
    html = ('<form action="common/login"><input name="username"><input type="password" name="password">'
            '<input type="hidden" name="token_login" value="t"><button type="submit" name="login">Вход</button></form>')
    action, fields = extract_form(html, 'token_login', SITE)
    assert action == 'https://site.example/section/common/login'
    assert fields == {'username': '', 'password': '', 'token_login': 't', 'login': 'Вход'}


def test_is_logged_in():
    assert is_logged_in(LOGOUT) and not is_logged_in('<a href="/login">')


# ---------------------------------------------------------------- scraper against a fake Elmonium website

LOGIN_PAGE = ('<html><form action="https://site.example/section/common/login" method="post">'
              '<input name="username"><input type="password" name="password">'
              '<input type="submit" name="login" value="Вход"><input type="hidden" name="token_login" value="L1">'
              '</form></html>')


class FakeResp:  # pylint: disable=too-few-public-methods

    def __init__(self, text, status=200):
        self.text, self.status_code = text, status
        self.headers = {'Content-Type': 'text/html; charset=utf-8'}
        self.encoding = 'utf-8'

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSite:
    """Minimal stateful fake Elmonium website: login, filter, 3 pages."""

    def __init__(self, password='secret', pages=None):
        self.password, self.logged_in, self.calls, self.posts = password, False, [], []
        self.headers, self.cookies = {}, None
        self.pages = pages or {
            1: [card(1, 'A', 30), card(2, 'B', 31, gender='Мъж')],
            2: [card(2, 'B', 31, gender='Мъж'), card(3, 'C', 32, online=False)],  # dup + offline
            3: [card(4, 'D', 33)],
        }

    def _page(self, n):
        return page(self.pages[n], n, has_next=n + 1 in self.pages, logged_in=True)

    def get(self, url, **_kw):
        self.calls.append(('GET', url))
        if not self.logged_in:
            return FakeResp(LOGIN_PAGE)
        n = int(url.split('page=')[1]) if 'page=' in url else 1
        return FakeResp(self._page(n))

    def post(self, url, data=None, **_kw):
        self.calls.append(('POST', url))
        self.posts.append((url, dict(data)))
        if url.endswith('common/login'):
            self.logged_in = data.get('password') == self.password and data.get('token_login') == 'L1'
            return FakeResp(page([]) if self.logged_in else LOGIN_PAGE)
        return FakeResp(self._page(1))


@pytest.fixture
def cfg(tmp_path):
    c = scraper.Config(username='me', password='secret', site_url=SITE)
    c.db_path = str(tmp_path / 'elm.sqlite')
    c.cookie_path = str(tmp_path / 'cookies.lwp')
    c.start_jitter_s = 0
    c.page_delay_s = (0, 0)
    return c


def test_run_once_logs_in_filters_and_paginates(cfg):
    site = FakeSite()
    status = scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False)
    assert status == 'ok'
    login = [d for u, d in site.posts if u.endswith('common/login')][0]
    assert login == {'username': 'me', 'password': 'secret', 'login': 'Вход', 'token_login': 'L1'}
    filt = [d for u, d in site.posts if u.endswith('screen/online')][0]
    assert filt['selGender'] == '' and filt['selCountry'] == '' and filt['token_filter'] == 'tok123'
    assert filt['selListType'] == '1'
    assert ('GET', 'https://site.example/section/screen/online&page=3') in site.calls
    conn = sqlite3.connect(cfg.db_path)
    assert conn.execute('SELECT status, pages, n_online FROM runs').fetchall() == [('ok', 3, 3)]
    assert sorted(r[0] for r in conn.execute('SELECT uid FROM sightings')) == [1, 2, 4]  # offline 3 excluded
    assert conn.execute('SELECT gender FROM profiles WHERE uid=2').fetchone() == ('M', )


def test_bad_password_then_backoff(cfg):
    for _ in range(cfg.login_backoff_after):
        assert scraper.run_once(cfg, scraper.SiteClient(cfg, FakeSite(password='other')),
                                sleep_jitter=False) == 'login_failed'
    site = FakeSite(password='other')
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'login_backoff'
    assert not site.calls  # did not touch Elmonium at all


def test_layout_change_is_error_not_empty_ok(cfg):

    class Broken(FakeSite):

        def _page(self, n):
            return f'<html>{LOGOUT}{FILTER_FORM}<div>new layout</div></html>'

    site = Broken()
    site.logged_in = True
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'error'


def test_backoff_expires(cfg):
    conn = db.connect(cfg.db_path)
    old = datetime.now(timezone.utc) - timedelta(hours=7)
    for _ in range(3):
        rid = db.start_run(conn, old, old)
        db.finish_run(conn, rid, old, 'login_failed')
    assert not scraper._in_login_backoff(conn, cfg, datetime.now(timezone.utc))


# ---------------------------------------------------------------- sessions / report

T0 = datetime(2026, 1, 5, 8, 0, tzinfo=timezone.utc)


def _snap(conn, minutes, uids, status='ok'):
    t = T0 + timedelta(minutes=minutes)
    rid = db.start_run(conn, t, t)
    profs = [Profile(u, f'n{u}', 30, 'F' if u % 2 else 'M', None, 'София', 'България', True) for u in uids]
    db.finish_run(conn, rid, t, status, pages=1, profiles=profs)


def test_sessions_split_on_absence_and_on_gaps(tmp_path):
    conn = db.connect(str(tmp_path / 'x.sqlite'))
    _snap(conn, 0, [1, 2])
    _snap(conn, 20, [1, 2])
    _snap(conn, 40, [1])
    _snap(conn, 60, [], status='error')  # failed run: ignored, does not break sessions by itself
    _snap(conn, 80, [1, 2])
    _snap(conn, 300, [1])  # >2.5 intervals later (PC was off): new session
    _snap(conn, 320, [1])
    _snap(conn, 340, [])
    s = {(x.uid, x.snapshots) for x in report.compute_sessions(conn)}
    assert report.snapshot_interval_minutes(conn) == 20
    # uid 1: 0,20,40,80 (failed run between keeps the chain: 40->80 is 2 intervals), then 300,320 after the gap
    assert s == {(1, 4), (1, 2), (2, 2), (2, 1)}
    one = [x for x in report.compute_sessions(conn) if x.uid == 1 and x.snapshots == 4][0]
    assert one.est_minutes == 80 + 20


def test_report_commands_run(tmp_path, capsys):
    path = str(tmp_path / 'r.sqlite')
    conn = db.connect(path)
    for m in range(0, 120, 20):
        _snap(conn, m, [1, 2, 3])
    conn.close()
    for argv in (['summary'], ['top'], ['top', '--gender', 'M'], ['profile', '1'], ['hours'],
                 ['export-sessions', str(tmp_path / 's.csv')]):
        report.main(['--db', path] + argv)
    out = capsys.readouterr().out
    assert 'profiles seen: 3' in out and 'n1' in out
    assert (tmp_path / 's.csv').read_text(encoding='utf-8-sig').startswith('uid,name,age,gender')
    report.main(['--db', path, 'prune', '--keep-days', '1'])
    assert 'deleted 6 runs' in capsys.readouterr().out


# ---------------------------------------------------------------- regressions from review


def test_throttle_page_mid_walk_is_error_not_partial_ok(cfg):

    class Throttled(FakeSite):

        def _page(self, n):
            if n == 2:
                return f'<html>{LOGOUT}<p>Too many requests</p></html>'
            return super()._page(n)

    assert scraper.run_once(cfg, scraper.SiteClient(cfg, Throttled()), sleep_jitter=False) == 'error'
    assert sqlite3.connect(cfg.db_path).execute('SELECT COUNT(*) FROM sightings').fetchone() == (0, )


def test_no_one_online_on_page_one_means_markup_changed(cfg):
    site = FakeSite(pages={1: [card(1, 'A', 30, online=False)]})
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'error'


def test_online_anywhere_wins_over_later_offline_card(cfg):
    site = FakeSite(pages={1: [card(1, 'A', 30)], 2: [card(2, 'B', 31), card(1, 'A', 30, online=False)]})
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'ok'
    assert sorted(r[0] for r in sqlite3.connect(cfg.db_path).execute('SELECT uid FROM sightings')) == [1, 2]


def test_user_jumping_to_top_mid_walk_is_caught_by_reread(cfg):

    class Churn(FakeSite):
        """uid 9 sits on page 3 at first, but became active and is on page 1 by the time page 3 is read."""

        def __init__(self):
            super().__init__(pages={1: [card(1, 'A', 30)], 2: [card(2, 'B', 31)], 3: [card(3, 'C', 32)]})
            self.reads = 0

        def get(self, url, **kw):
            if 'page=3' in url:
                self.pages[1] = [card(9, 'Mover', 40), card(1, 'A', 30)]
            return super().get(url, **kw)

    assert scraper.run_once(cfg, scraper.SiteClient(cfg, Churn()), sleep_jitter=False) == 'ok'
    assert 9 in {r[0] for r in sqlite3.connect(cfg.db_path).execute('SELECT uid FROM sightings')}


def test_session_lost_mid_run_relogs_once_and_is_not_a_login_failure(cfg):

    class Expiring(FakeSite):

        def __init__(self):
            super().__init__()
            self.expired = False

        def get(self, url, **kw):
            if 'page=2' in url and not self.expired:
                self.expired, self.logged_in = True, False
            return super().get(url, **kw)

    site = Expiring()
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'ok'
    assert sum(1 for u, _ in site.posts if u.endswith('common/login')) == 2


def test_stale_running_rows_are_closed(cfg):
    conn = db.connect(cfg.db_path)
    db.start_run(conn, T0, T0)  # simulates a run killed by systemd
    conn.close()
    scraper.run_once(cfg, scraper.SiteClient(cfg, FakeSite()), sleep_jitter=False)
    rows = sqlite3.connect(cfg.db_path).execute('SELECT status FROM runs ORDER BY id').fetchall()
    assert rows == [('error', ), ('ok', )]


def test_interrupt_marks_run_as_error(cfg):

    class Killed(FakeSite):

        def get(self, url, **kw):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        scraper.run_once(cfg, scraper.SiteClient(cfg, Killed()), sleep_jitter=False)
    assert sqlite3.connect(cfg.db_path).execute('SELECT status FROM runs').fetchall() == [('error', )]


def test_upsert_does_not_blank_known_city(tmp_path):
    conn = db.connect(str(tmp_path / 'u.sqlite'))
    for city in ('Варна', ''):
        rid = db.start_run(conn, T0, T0)
        db.finish_run(conn, rid, T0, 'ok', profiles=[Profile(5, 'n', 30, 'F', None, city, '', True)])
    assert conn.execute('SELECT city FROM profiles WHERE uid=5').fetchone() == ('Варна', )


def test_days_zero_rejected(tmp_path):
    with pytest.raises(SystemExit):
        report.main(['--db', str(tmp_path / 'z.sqlite'), 'prune', '--keep-days', '0'])


# ---------------------------------------------------------------- pause switch


def test_paused_never_contacts_site_or_db(cfg):
    cfg.paused = True
    site = FakeSite()
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'paused'
    assert not site.calls and not site.posts
    assert not os.path.exists(cfg.db_path)  # nothing recorded, no fake "everyone offline" snapshot


@pytest.mark.parametrize('value,expected', [('true', True), ("'TRUE'", True), ('1', True), ('yes', True),
                                            ('false', False), ('', False), ('0', False)])
def test_is_paused_parsing(monkeypatch, value, expected):
    monkeypatch.setenv('ELM_PAUSED', value)
    assert scraper.is_paused() is expected


def test_from_env_reads_pause(monkeypatch):
    monkeypatch.setenv('ELM_SITE_URL', 'https://site.example/section')
    monkeypatch.setenv('ELM_SITE_USERNAME', 'u')
    monkeypatch.setenv('ELM_SITE_PASSWORD', 'p')
    monkeypatch.setenv('ELM_PAUSED', 'true')
    cfg = scraper.Config.from_env()
    assert cfg.paused and cfg.site_url == SITE and (cfg.username, cfg.password) == ('u', 'p')


@pytest.mark.parametrize('value', ['', '   ', 'site.example/section/', 'ftp://site.example/'])
def test_from_env_requires_site_url(monkeypatch, value):
    monkeypatch.setattr(scraper, 'load_dotenv', lambda *a, **k: False)
    monkeypatch.setenv('ELM_SITE_URL', value)
    monkeypatch.setenv('ELM_SITE_USERNAME', 'u')
    monkeypatch.setenv('ELM_SITE_PASSWORD', 'p')
    with pytest.raises(SystemExit, match='ELM_SITE_URL is not set'):
        scraper.Config.from_env()


@pytest.mark.parametrize('pasted, expected', [
    ('https://site.example/section/', SITE),
    ('https://site.example/section', SITE),
    ('  "https://site.example/section"  ', SITE),
    ('https://site.example/section/?lang=en', SITE),
    ('https://site.example/section#top', SITE),
    ('https://site.example/section/?a=1#frag', SITE),
    ('https://site.example/section/screen', SITE),
    ('https://site.example/section/screen/online&page=3', SITE),
    ('https://site.example/section/screen&x=1', SITE),
    ('https://site.example/section/screen/profile&uid=7?ref=x#photos', SITE),
    ('https://site.example/section/screenshots', 'https://site.example/section/screenshots/'),
    ('http://site.example:8080', 'http://site.example:8080/'),
    ('https://site.example/?screen/x', 'https://site.example/'),
    ('', ''),
    ('   ', ''),
    ('site.example/section/', ''),
    ('ftp://site.example/', ''),
    ('https://', ''),
])
def test_normalize_site_url_cleans_pasted_address(pasted, expected):
    """Mirrors deploy/setup.sh normalize_site_url: drop ?query and #fragment, cut from /screen on, trailing '/'."""
    assert scraper.normalize_site_url(pasted) == expected


def test_from_env_cleans_pasted_address(monkeypatch):
    monkeypatch.setattr(scraper, 'load_dotenv', lambda *a, **k: False)
    monkeypatch.setenv('ELM_SITE_URL', 'https://site.example/section/screen/online&page=2?x=1#y')
    monkeypatch.setenv('ELM_SITE_USERNAME', 'u')
    monkeypatch.setenv('ELM_SITE_PASSWORD', 'p')
    assert scraper.Config.from_env().site_url == SITE


def test_client_requires_site_url(cfg):
    cfg.site_url = ''
    with pytest.raises(SystemExit, match='ELM_SITE_URL'):
        scraper.SiteClient(cfg, FakeSite())


def test_origin_and_referer_derived_from_site_url(cfg):
    site = FakeSite()
    assert scraper.run_once(cfg, scraper.SiteClient(cfg, site), sleep_jitter=False) == 'ok'
    client = scraper.SiteClient(cfg, FakeSite())
    assert client.origin == 'https://site.example' and client.online_url == SITE + 'screen/online'
    assert all(u.startswith(SITE) for _, u in site.calls)
