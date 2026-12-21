"""HTML parsing for Elmonium's pages (pure functions, no network)."""
import re
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

UID_RE = re.compile(r'[?&]uid=(\d+)')
NAME_AGE_RE = re.compile(r'^(?P<name>.*?)(?:,\s*(?P<age>\d{1,3})\s*г\.?)?$')
GENDER = {'Мъж': 'M', 'Жена': 'F'}


@dataclass(frozen=True)
class Profile:
    """One card from the "who is online" list (screen/online, list view)."""
    uid: int
    name: str
    age: Optional[int]
    gender: Optional[str]  # 'M' | 'F' | None
    seeking: Optional[str]  # 'M' | 'F' | None
    city: str
    country: str
    online: bool


def _text(node) -> str:
    return ' '.join(node.get_text(' ', strip=True).split()) if node else ''


def is_logged_in(html: str) -> bool:
    """Logged-in pages always render a logout link."""
    return 'common/logout' in html


def _info_fields(info) -> Dict[str, str]:
    """Turn ``<div><b>Пол:</b> Жена</div>`` rows into {'Пол': 'Жена', ...}."""
    out = {}
    if info is None:
        return out
    for b in info.find_all('b'):
        label = _text(b).rstrip(':').strip()
        row = b.parent
        value = _text(row)
        if value.startswith(_text(b)):
            value = value[len(_text(b)):].strip()
        out.setdefault(label, value)
    return out


def parse_online_list(html: str) -> List[Profile]:
    """Parse cards from screen/online in list view (selListType=1).

    Only ``.listSmallContainer`` holds results; the right sidebar ("Избрани") uses ``.listGallery`` and is ignored.
    The list also contains a few recently-offline profiles; ``online`` tells them apart.
    """
    soup = BeautifulSoup(html, 'html.parser')
    container = soup.select_one('.listSmallContainer')
    if container is None:
        return []
    seen: Dict[int, Profile] = {}
    for card in container.select('div.listSmall'):
        head = card.select_one('.top .left a[href]') or card.find('a', href=UID_RE)
        if head is None or not UID_RE.search(head['href']):
            continue
        uid = int(UID_RE.search(head['href']).group(1))
        m = NAME_AGE_RE.match(_text(head))
        name = (m.group('name') if m else _text(head)).strip()
        thumb = card.select_one('.middle a.thumbnail[title]')
        if thumb and thumb['title'].strip():
            name = thumb['title'].strip()  # full name, never truncated
        info = _info_fields(card.select_one('.middle .info'))
        status = card.select_one('div.onlinestatus')
        seen[uid] = Profile(uid=uid,
                            name=name,
                            age=int(m.group('age')) if m and m.group('age') else None,
                            gender=GENDER.get(info.get('Пол')),
                            seeking=GENDER.get(info.get('Търси')),
                            city=info.get('Град', ''),
                            country=info.get('Държава', ''),
                            online=bool(status and 'online' in (status.get('class') or [])))
    return list(seen.values())


def has_next_page(html: str, current_page: int) -> bool:
    """True if the page contains an <a> link to ``page=current_page + 1`` of the same listing."""
    soup = BeautifulSoup(html, 'html.parser')
    page_re = re.compile(r'(?:online|searchq)&(?:amp;)?page=(\d+)(?:\D|$)')
    for a in soup.find_all('a', href=page_re):
        if int(page_re.search(a['href']).group(1)) == current_page + 1:
            return True
    return False


def extract_form(html: str, marker_field: str, base_url: str = ''):
    """Return (action_url, fields) of the <form> containing an input named ``marker_field``.

    Fields include hidden inputs (CSRF tokens), text inputs, checked checkboxes, selected <option>s and the submit
    button — i.e. what a browser would send. A relative ``action`` is resolved against ``base_url`` (Elmonium's
    ELM_SITE_URL). A form without ``action`` posts to the current page (returned as '' so the caller can substitute
    it). Returns (None, {}) if no such form.
    """
    soup = BeautifulSoup(html, 'html.parser')
    marker = soup.find(attrs={'name': marker_field})
    form = marker.find_parent('form') if marker else None
    if form is None:
        return None, {}
    fields = {}
    for inp in form.find_all('input'):
        name = inp.get('name')
        if not name:
            continue
        typ = (inp.get('type') or 'text').lower()
        if typ in ('checkbox', 'radio') and not inp.has_attr('checked'):
            continue
        if typ in ('image', 'reset', 'file', 'button'):
            continue
        fields[name] = inp.get('value', 'on' if typ in ('checkbox', 'radio') else '')
    for btn in form.find_all('button'):
        name = btn.get('name')
        if name and (btn.get('type') or 'submit').lower() == 'submit' and name not in fields:
            fields[name] = btn.get('value', _text(btn))
    for sel in form.find_all('select'):
        name = sel.get('name')
        if not name:
            continue
        opt = sel.find('option', selected=True) or sel.find('option')
        fields[name] = opt.get('value', _text(opt)) if opt else ''
    action = form.get('action')
    return (urljoin(base_url, action) if action else ''), fields
