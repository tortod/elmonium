"""Build a demo database with FICTIONAL profiles to preview the dashboard: ``python -m elm_tracker.demo data/demo.sqlite``.

Names are generated from generic first names; uids are in a range Elmonium does not use (900000000+).
"""
import random
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import db
from .parser import Profile

F_NAMES = ['Мария', 'Елена', 'Ива', 'Десислава', 'Гергана', 'Николета', 'Ани', 'Силвия', 'Виктория', 'Petya', 'Anna',
           'Radost', 'Теодора', 'Йоана', 'Михаела', 'Габриела', 'Светла', 'Невена']
M_NAMES = ['Иван', 'Георги', 'Димитър', 'Николай', 'Петър', 'Стефан', 'Мартин', 'Alex', 'Kris', 'Владимир', 'Калоян',
           'Борис', 'Тодор', 'Емил']
CITIES = ['София'] * 6 + ['Пловдив'] * 3 + ['Варна'] * 3 + ['Бургас'] * 2 + ['Русе', 'Стара Загора', 'Плевен', 'Велико Търново']
FOREIGN = [('Bucharest', 'Румъния'), ('Brașov', 'Румъния'), ('Ниш', 'Сърбия'), ('Skopje', 'Македония')]


def build(path: str, n_profiles: int = 900, days: int = 21, interval_min: int = 20, seed: int = 7):
    """Simulate snapshots: each profile has preferred hours, a daily probability and a typical session length."""
    rnd = random.Random(seed)
    tz = ZoneInfo('Europe/Sofia')
    people = []
    for i in range(n_profiles):
        female = rnd.random() < 0.55
        name = rnd.choice(F_NAMES if female else M_NAMES)
        city, country = (rnd.choice(FOREIGN) if rnd.random() < 0.1 else (rnd.choice(CITIES), 'България'))
        people.append(
            dict(p=Profile(uid=900000000 + i,
                           name=name + ('' if rnd.random() < 0.6 else ' ' + rnd.choice('АБВГДЕИКМНПРСТ') + '.'),
                           age=rnd.randint(19, 68),
                           gender='F' if female else 'M',
                           seeking=rnd.choice(['M', 'M', 'M', None]) if female else rnd.choice(['F', 'F', 'F', None]),
                           city=city,
                           country=country,
                           online=True),
                 hours=rnd.sample(range(24), 1) + [rnd.choice([12, 13, 20, 21, 22, 23])],
                 daily=rnd.uniform(0.15, 0.9),
                 weekend=rnd.uniform(0.6, 1.6),
                 length=rnd.choice([1, 1, 2, 2, 3, 4, 6])))  # session length in snapshots
    conn = db.connect(path)
    start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(days=days)
    steps = days * 24 * 60 // interval_min
    active_until = {}
    for k in range(steps):
        t = start + timedelta(minutes=k * interval_min)
        local = t.astimezone(tz)
        run_id = db.start_run(conn, t, local)
        if rnd.random() < 0.01:
            db.finish_run(conn, run_id, t, 'error', error='demo: simulated network error')
            continue
        online = []
        for person in people:
            uid = person['p'].uid
            if active_until.get(uid, -1) >= k:
                online.append(person['p'])
                continue
            near = min(min(abs(local.hour - hh), 24 - abs(local.hour - hh)) for hh in person['hours'])
            p = person['daily'] / 24 * (5.0 if near == 0 else 2.0 if near == 1 else 0.25)
            p *= person['weekend'] if local.weekday() >= 5 else 1
            if rnd.random() < p:
                active_until[uid] = k + rnd.randint(0, person['length']) - 1 + 1
                online.append(person['p'])
        db.finish_run(conn, run_id, t + timedelta(seconds=70), 'ok', pages=max(1, len(online) // 20 + 1),
                      profiles=online)
    conn.close()
    return steps


if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else 'data/demo.sqlite'
    print(f'built {build(out)} demo snapshots in {out}')
