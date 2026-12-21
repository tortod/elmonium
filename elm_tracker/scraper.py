"""One snapshot: log in if needed, search online profiles, store them. Run via ``python -m elm_tracker.scraper``.

Designed to be started by a scheduler (systemd timer / cron / Task Scheduler) every N minutes.
"""
import logging
import os
import random
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.cookiejar import LWPCookieJar
from typing import Dict, List, Tuple
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

from . import db
from .parser import Profile, extract_form, has_next_page, is_logged_in, parse_online_list

LOG = logging.getLogger('elm_tracker')

# "Who is online" filter. Empty selGender / selCountry = everyone, all countries.
# selSort=accessedDesc keeps recently-offline profiles at the tail. While we page, active users jump to the top
# (onto pages already read), so fetch_online re-reads the first pages at the end. Duplicates are merged by uid.
# selListType=1 (list view) is required by the parser.
DEFAULT_FILTER = 'selGender=&selCountry=&searchCity=&selCity=&selArea=&selFromAge=&selToAge=&selSort=accessedDesc'

HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                   'Chrome/131.0.0.0 Safari/537.36'),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'bg-BG,bg;q=0.9,en;q=0.8',
}


def is_paused() -> bool:
    """The single off switch: ELM_PAUSED=true in .env (set by `elmctl pause`)."""
    return os.environ.get('ELM_PAUSED', '').strip().strip("'\"").lower() in ('1', 'true', 'yes', 'on')


SITE_URL_MISSING = 'ELM_SITE_URL is not set — run sudo bash deploy/setup.sh'


def normalize_site_url(url: str) -> str:
    """Clean a pasted Elmonium address the same way deploy/setup.sh does before saving it.

    Strips quotes/whitespace, drops a ``#fragment`` and a ``?query``, cuts everything from a ``/screen`` page
    onwards (so an address copied while on a page inside the section still gives the section's base address) and
    ensures a trailing '/'. Returns '' for an empty or non-http(s) value.
    """
    url = (url or '').strip().strip("'\"").strip()
    if not url:
        return ''
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return ''
    url = url.split('#', 1)[0].split('?', 1)[0]
    path = urlsplit(url).path
    if path.endswith('/screen') or '/screen/' in path or '/screen&' in path:
        url = url[:url.index('/screen', len(url) - len(path))]
    return url if url.endswith('/') else url + '/'


class LoginError(Exception):
    """Credentials rejected or login form not found."""


class ScrapeError(Exception):
    """Page structure not as expected."""


class SessionLost(ScrapeError):
    """Logged out in the middle of a run (not a credentials problem)."""


@dataclass
class Config:
    """Runtime settings, read from environment / .env."""
    username: str
    password: str
    site_url: str = ''  # ELM_SITE_URL: base URL of Elmonium's section, ending with '/'
    db_path: str = 'data/elm.sqlite'
    cookie_path: str = 'data/cookies.lwp'
    tz: str = 'Europe/Sofia'
    filters: Dict[str, str] = field(
        default_factory=lambda: dict(parse_qsl(DEFAULT_FILTER, keep_blank_values=True)))
    max_pages: int = 60
    start_jitter_s: int = 60
    page_delay_s: Tuple[float, float] = (1.5, 4.0)
    login_backoff_after: int = 3
    login_backoff_hours: float = 6.0
    deadline_s: int = 480  # must stay below TimeoutStartSec=10min in elm-tracker.service
    refetch_pages: int = 2
    paused: bool = False  # ELM_PAUSED=true: never contact Elmonium

    @classmethod
    def from_env(cls) -> 'Config':
        """Build config from environment variables (loads .env from the working directory)."""
        load_dotenv()
        site_url = normalize_site_url(os.environ.get('ELM_SITE_URL', ''))
        if not site_url:
            raise SystemExit(SITE_URL_MISSING)
        user, pwd = os.environ.get('ELM_SITE_USERNAME'), os.environ.get('ELM_SITE_PASSWORD')
        if not user or not pwd:
            raise SystemExit('ELM_SITE_USERNAME and ELM_SITE_PASSWORD must be set — run sudo bash deploy/setup.sh')
        cfg = cls(username=user, password=pwd, site_url=site_url)
        cfg.db_path = os.environ.get('ELM_DB_PATH', cfg.db_path)
        cfg.cookie_path = os.environ.get('ELM_COOKIE_PATH', cfg.cookie_path)
        cfg.tz = os.environ.get('ELM_TIMEZONE', cfg.tz)
        cfg.filters.update(dict(parse_qsl(os.environ.get('ELM_FILTER_PARAMS', ''), keep_blank_values=True)))
        cfg.max_pages = int(os.environ.get('ELM_MAX_PAGES', cfg.max_pages))
        cfg.start_jitter_s = int(os.environ.get('ELM_START_JITTER_SECONDS', cfg.start_jitter_s))
        cfg.paused = is_paused()
        return cfg


def _decode(resp: requests.Response) -> str:
    if 'charset' not in resp.headers.get('Content-Type', '').lower():
        resp.encoding = 'utf-8'
    return resp.text


class SiteClient:
    """Thin wrapper around a requests.Session with persisted cookies."""

    def __init__(self, cfg: Config, session: requests.Session = None):
        self.cfg = cfg
        self.base_url = normalize_site_url(cfg.site_url)
        if not self.base_url:
            raise SystemExit(SITE_URL_MISSING)
        parts = urlsplit(self.base_url)
        self.origin = f'{parts.scheme}://{parts.netloc}'
        self.online_url = self.base_url + 'screen/online'
        self.s = session or requests.Session()
        self.s.headers.update(HEADERS)
        os.makedirs(os.path.dirname(os.path.abspath(cfg.cookie_path)), exist_ok=True)
        jar = LWPCookieJar(cfg.cookie_path)
        if os.path.exists(cfg.cookie_path):
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
            except Exception:  # pylint: disable=broad-except
                LOG.warning('cookie file unreadable, starting fresh')
        self.s.cookies = jar

    def save_cookies(self):
        """Persist session cookies so the next run can skip logging in."""
        self.s.cookies.save(ignore_discard=True, ignore_expires=True)
        try:
            os.chmod(self.cfg.cookie_path, 0o600)
        except OSError:
            pass

    def get(self, url: str, **kw) -> str:
        """GET and return decoded HTML."""
        resp = self.s.get(url, timeout=30, **kw)
        resp.raise_for_status()
        return _decode(resp)

    def post(self, url: str, data: dict, referer: str) -> str:
        """POST a form and return decoded HTML (redirects followed)."""
        resp = self.s.post(url,
                           data=data,
                           timeout=30,
                           headers={
                               'Referer': referer,
                               'Origin': self.origin
                           })
        resp.raise_for_status()
        return _decode(resp)

    def login(self):
        """Submit the login form from the logged-out home page."""
        LOG.info('logging in')
        self.s.cookies.clear()
        html = self.get(self.base_url)
        if is_logged_in(html):
            return
        action, fields = extract_form(html, 'token_login', self.base_url)
        if action is None:
            raise LoginError('login form (token_login) not found on home page')
        action = action or self.base_url
        fields['username'] = self.cfg.username
        fields['password'] = self.cfg.password
        fields.setdefault('login', 'Вход')
        html = self.post(action, fields, referer=self.base_url)
        if not is_logged_in(html):
            raise LoginError('login rejected (no logout link after submitting credentials)')
        self.save_cookies()

    def _get_list_page(self, url: str, label: str) -> List[Profile]:
        """GET one result page and insist it really is a result page (not a throttle/error page)."""
        html = self.get(url, headers={'Referer': self.online_url})
        self._last_html = html
        return self._check_list(html, label)

    @staticmethod
    def _check_list(html: str, label: str) -> List[Profile]:
        if not is_logged_in(html):
            raise SessionLost(f'session lost on {label}')
        if 'listSmallContainer' not in html:
            raise ScrapeError(f'{label}: result list (listSmallContainer) not found - throttled or layout changed?')
        cards = parse_online_list(html)
        if not cards:
            raise ScrapeError(f'{label}: list container present but 0 cards parsed - layout changed?')
        return cards

    def fetch_online(self) -> Tuple[List[Profile], int]:
        """Apply the online filter and walk all result pages. Returns (profiles, pages_fetched).

        Raises ScrapeError rather than returning partial data, so a bad snapshot is recorded as 'error' and
        excluded from analysis instead of looking like "these people were offline".
        """
        deadline = time.monotonic() + self.cfg.deadline_s
        html = self.get(self.online_url)
        if not is_logged_in(html):
            self.login()
            html = self.get(self.online_url)
            if not is_logged_in(html):
                raise LoginError('still logged out after login')
        action, fields = extract_form(html, 'token_filter', self.base_url)
        if action is None:
            raise ScrapeError('online filter form (token_filter) not found')
        fields.update(self.cfg.filters)
        fields['selListType'] = '1'
        # 302 -> GET screen/online (page 1)
        html = self.post(action or self.online_url, fields, referer=self.online_url)
        cards = self._check_list(html, 'page 1')
        if not any(p.online for p in cards):
            raise ScrapeError('page 1: cards parsed but none online - online-status markup changed?')

        by_uid: Dict[int, Profile] = {}
        prev_uids = None

        def merge(batch):
            for p in batch:
                old = by_uid.get(p.uid)
                # A profile seen online anywhere during this snapshot counts as online.
                by_uid[p.uid] = p if old is None or (p.online and not old.online) else old

        merge(cards)
        page = 1
        self._last_html = html
        while has_next_page(self._last_html, page) and page < self.cfg.max_pages:
            if time.monotonic() > deadline:
                raise ScrapeError(f'deadline of {self.cfg.deadline_s}s exceeded at page {page}')
            time.sleep(random.uniform(*self.cfg.page_delay_s))
            page += 1
            batch = self._get_list_page(f'{self.online_url}&page={page}', f'page {page}')
            uids = {p.uid for p in batch}
            if uids == prev_uids:  # Elmonium repeating the same page: stop instead of looping
                LOG.warning('page %d identical to previous page; stopping', page)
                break
            prev_uids = uids
            merge(batch)
        if page >= self.cfg.max_pages and has_next_page(self._last_html, page):
            raise ScrapeError(f'more than ELM_MAX_PAGES={self.cfg.max_pages} pages; raise the limit')
        # The list is sorted by last activity: users active during the walk jump to the top, onto pages we already
        # read. Re-reading the first pages at the end catches them.
        for again in range(1, min(self.cfg.refetch_pages, page) + 1):
            time.sleep(random.uniform(*self.cfg.page_delay_s))
            url = self.online_url if again == 1 else f'{self.online_url}&page={again}'
            merge(self._get_list_page(url, f're-read of page {again}'))
        self.save_cookies()
        return list(by_uid.values()), page


def _in_login_backoff(conn, cfg: Config, now_utc: datetime) -> bool:
    """Avoid hammering the login form (account lock risk) after repeated login failures."""
    recent = db.recent_statuses(conn, cfg.login_backoff_after + 20)
    fails = []
    for status, started in recent:
        if status == 'login_backoff':
            continue
        if status != 'login_failed':
            break
        fails.append(started)
    if len(fails) < cfg.login_backoff_after:
        return False
    last_attempt = datetime.fromisoformat(fails[0])
    return now_utc - last_attempt < timedelta(hours=cfg.login_backoff_hours)


def run_once(cfg: Config, client: SiteClient = None, sleep_jitter: bool = True) -> str:
    """Take one snapshot and record it. Returns the run status."""
    if cfg.paused:
        LOG.info('collection is paused (ELM_PAUSED=true); not contacting Elmonium')
        return 'paused'
    if sleep_jitter and cfg.start_jitter_s > 0:
        time.sleep(random.uniform(0, cfg.start_jitter_s))
    conn = db.connect(cfg.db_path)
    run_id = None
    try:
        db.mark_stale_running(conn)
        now = datetime.now(timezone.utc)
        run_id = db.start_run(conn, now, now.astimezone(ZoneInfo(cfg.tz)))
        if _in_login_backoff(conn, cfg, now):
            LOG.error('login failed repeatedly; skipping until backoff expires (check credentials)')
            db.finish_run(conn, run_id, datetime.now(timezone.utc), 'login_backoff')
            return 'login_backoff'
        client = client or SiteClient(cfg)
        try:
            try:
                profiles, pages = client.fetch_online()
            except SessionLost as exc:
                LOG.warning('%s; retrying once with a fresh login', exc)
                client.s.cookies.clear()
                profiles, pages = client.fetch_online()
        except LoginError as exc:
            LOG.error('login failed: %s', exc)
            db.finish_run(conn, run_id, datetime.now(timezone.utc), 'login_failed', error=str(exc))
            return 'login_failed'
        except Exception as exc:  # pylint: disable=broad-except
            LOG.exception('snapshot failed')
            db.finish_run(conn, run_id, datetime.now(timezone.utc), 'error', error=f'{type(exc).__name__}: {exc}')
            return 'error'
        n = db.finish_run(conn, run_id, datetime.now(timezone.utc), 'ok', pages=pages, profiles=profiles)
        LOG.info('ok: %d online profiles over %d page(s)', n, pages)
        return 'ok'
    except BaseException as exc:  # SIGTERM (systemd timeout), Ctrl+C, unexpected bugs: never leave 'running' behind
        if run_id is not None:
            try:
                db.finish_run(conn, run_id, datetime.now(timezone.utc), 'error',
                              error=f'interrupted: {type(exc).__name__}: {exc}')
            except Exception:  # pylint: disable=broad-except
                pass
        raise
    finally:
        conn.close()


def _sigterm(_signum, _frame):
    raise SystemExit('SIGTERM')


def main():
    """CLI entry point. ``--now`` skips the random start delay (for manual testing)."""
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    signal.signal(signal.SIGTERM, _sigterm)
    status = run_once(Config.from_env(), sleep_jitter='--now' not in sys.argv)
    sys.exit(0 if status in ('ok', 'paused') else 1)


if __name__ == '__main__':
    main()
