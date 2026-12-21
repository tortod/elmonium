"""Web API tests against a demo database of fictional profiles."""
# pylint: disable=missing-function-docstring,redefined-outer-name
import pytest

from elm_tracker import demo, passwords, web

ADMIN, PASSWORD = 'admin', 'correct horse battery'
HEADERS = {'X-Requested-With': 'elmonium'}


def login(client, username=ADMIN, password=PASSWORD, remember=False):
    """Sign in through the real endpoint, exactly like the single-page app does."""
    return client.post('/api/login', json={'username': username, 'password': password, 'remember': remember},
                       headers=HEADERS)


@pytest.fixture(scope='module')
def client(tmp_path_factory):
    path = str(tmp_path_factory.mktemp('web') / 'demo.sqlite')
    demo.build(path, n_profiles=60, days=3)
    mp = pytest.MonkeyPatch()
    mp.setenv('ELM_DB_PATH', path)
    mp.setenv('ELM_ADMIN_USER', ADMIN)
    mp.setenv('ELM_ADMIN_PASSWORD_HASH', passwords.hash_password(PASSWORD))
    mp.setenv('ELM_SECRET_KEY', passwords.new_secret())
    mp.setenv('ELM_SITE_URL', 'https://site.example/section/')
    mp.delenv('ELM_WEB_ALLOW_NO_AUTH', raising=False)
    web.app.config['TESTING'] = True
    web._limiter.reset()  # pylint: disable=protected-access
    with web.app.test_client() as c:
        assert login(c).status_code == 200
        yield c
    mp.undo()


def test_auth_required(client):
    with web.app.test_client() as anonymous:
        r = anonymous.get('/api/meta')
        assert r.status_code == 401 and r.json == {'error': 'login required'}


def test_meta_and_security_headers(client):
    r = client.get('/api/meta')
    assert r.status_code == 200 and r.json['ok_runs'] > 100 and r.json['tz'] == 'Europe/Sofia'
    assert r.json['user'] == ADMIN and r.json['site_configured'] is True
    assert "script-src 'self'" in r.headers['Content-Security-Policy']


def test_overview_shapes_and_filters(client):
    all_ = client.get('/api/overview?days=all').json
    women = client.get('/api/overview?days=all&gender=F').json
    assert len(all_['heatmap']) == 7 and all(len(r) == 24 for r in all_['heatmap'])
    assert all_['kpi']['tracked'] >= women['kpi']['tracked'] > 0
    assert all(p['M'] == 0 for p in women['series'])
    assert all_['series'][0].keys() >= {'t', 'M', 'F', 'total'}
    assert client.get('/api/overview?gender=X').status_code == 400


def test_people_search_sort_page(client):
    everyone = client.get('/api/people?days=all').json
    assert everyone['total'] > 0
    mins = [r['total_min'] for r in everyone['rows']]
    assert mins == sorted(mins, reverse=True)
    first = everyone['rows'][0]
    q = first['name'].split()[0].lower()  # lower-case Cyrillic must still match
    hit = client.get('/api/people', query_string={'days': 'all', 'q': q}).json
    assert any(r['uid'] == first['uid'] for r in hit['rows'])
    by_id = client.get('/api/people', query_string={'days': 'all', 'q': str(first['uid'])}).json
    assert [r['uid'] for r in by_id['rows']] == [first['uid']]
    ages = [r['age'] for r in client.get('/api/people?days=all&sort=age&age_min=30&age_max=40').json['rows']]
    assert ages == sorted(ages) and all(30 <= a <= 40 for a in ages)
    assert client.get('/api/people?sort=nope').status_code == 400


def test_profile(client):
    uid = client.get('/api/people?days=all').json['rows'][0]['uid']
    p = client.get(f'/api/profile/{uid}?days=all').json
    assert p['profile']['uid'] == uid
    assert p['profile']['url'] == f'https://site.example/section/screen/profile&uid={uid}'
    assert p['kpi']['sessions'] == len(p['sessions']) > 0
    assert all(v is None or 0 <= v <= 1 for row in p['heatmap'] for v in row)
    assert client.get('/api/profile/1').status_code == 404


def test_profile_url_null_without_site(client, monkeypatch):
    monkeypatch.delenv('ELM_SITE_URL')
    uid = client.get('/api/people?days=all').json['rows'][0]['uid']
    assert client.get(f'/api/profile/{uid}').json['profile']['url'] is None
    assert client.get('/api/meta').json['site_configured'] is False


def test_spa_served(client):
    r = client.get('/')
    assert r.status_code == 200 and b'<div id="root">' in r.data


def test_meta_reports_pause_and_interval(client, monkeypatch):
    assert client.get('/api/meta').json['paused'] is False
    assert client.get('/api/meta').json['interval_minutes'] == 60
    monkeypatch.setenv('ELM_PAUSED', 'true')
    monkeypatch.setenv('ELM_INTERVAL_MINUTES', '30')
    meta = client.get('/api/meta').json
    assert meta['paused'] is True and meta['interval_minutes'] == 30


def test_profile_link_uses_cleaned_site_address(monkeypatch):
    monkeypatch.setenv('ELM_SITE_URL', 'https://www.site.example/section/screen/online&page=2?x=1#top')
    assert web.site_url() == 'https://www.site.example/section/'
    monkeypatch.setenv('ELM_SITE_URL', '')
    assert web.site_url() is None
