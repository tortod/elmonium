# Elmonium

Elmonium is a self-hosted tracker for the public **"online now" list of the Elmonium dating website**. On a schedule
(hourly by default) it signs in to the Elmonium website with **the owner's own account**, takes a snapshot of who is
online (name, age, gender, seeking, city, country), stores it in SQLite and shows analytics in a password-protected
web dashboard: how long each profile stays online, and at what hours and on which days.

It runs headless on an always-on box (the reference machine is a Lenovo ThinkCentre M600 with Ubuntu 24.04 LTS), so
your laptop can be off. You reach the dashboard from your home network or, from anywhere, through Tailscale.

- **Installing it on the Lenovo:** follow the step-by-step guide in [INSTALL.md](INSTALL.md).
- **This README** is the developer and operator overview.

The Elmonium website's real name and address never appear in this repository. Its address is a setting
(`ELM_SITE_URL`) that you type into the setup wizard and that is stored only in `/opt/elm-online-tracker/.env` on the
Lenovo.

## Architecture

```
 systemd timer  elm-tracker.timer        (every ELM_INTERVAL_MINUTES, default 60; elmctl pause/resume/interval)
      │
      ▼
 collector      python -m elm_tracker.scraper
      │           1. GET  <ELM_SITE_URL>screen/online   reuses saved cookies; signs in only when the session expired
      │           2. POST the filter form               all genders, all countries, sorted by last login, list view
      │           3. GET  further pages 2…N             20 cards per page, 1.5–4 s pause between pages
      │           4. re-read pages 1–2                  catches people who jumped to the top during the run
      ▼
 SQLite         data/elm.sqlite
      │           raw:        runs, profiles, sightings
      │           aggregates: run_counts, sessions, uid_hours   (updated incrementally after each run, see db.py)
      ▼
 JSON API       elm_tracker/web.py           Flask app served by waitress (elm-web.service, port 8080)
      │           login + signed session cookie, /api/overview, /api/people, /api/profile/<uid>, /api/export/*
      ▼
 SPA            frontend/  →  elm_tracker/web_static/   React 19 + TypeScript + Vite, served at /static/
                  Login, Overview, People, Profile, Data
```

A third unit, `elm-backup.timer`, makes a daily consistent copy of the database.

### Data model

| table | what |
|---|---|
| `runs` | one row per snapshot: time (UTC + local hour/weekday), `status` (`ok` / `error` / `login_failed` / `login_backoff`), pages, online count |
| `profiles` | one row per `uid` (stable Elmonium id; names are not unique): latest name, age, gender, seeking, city, country, first/last seen |
| `sightings` | `(run_id, uid)`: this profile was online in this snapshot |
| `run_counts`, `sessions`, `uid_hours` | incremental aggregates so the dashboard stays fast on a 4 GB box with years of data |

**Sessions** are built from consecutive *successful* snapshots. If two successful snapshots are more than 2.5× the
interval apart (PC off, Elmonium down), the chain breaks instead of inventing online time. Duration ≈
`last − first + 1 interval`. The resolution equals the interval: a 5-minute visit between two snapshots is never seen.

**Bad snapshots are never half-saved.** Layout changes, throttle pages, a page with 0 cards, a run over 8 minutes or a
killed process are recorded as `status=error` and left out of the analysis, so they never look like "everyone went
offline".

## Dashboard

Open `http://<lenovo-ip>:8080` (home network) or `http://<tailscale-name-or-ip>:8080` (anywhere, via Tailscale) and
sign in with the admin user you chose in the wizard.

| View | What you see |
|---|---|
| **Sign in** | username, password (show/hide), "Keep me signed in for 30 days" |
| **Overview** | online now / average / peak, online over time (men vs women), weekday × hour heatmap, top 10, collection health |
| **People** | search by name, city or id (Cyrillic, case-insensitive); filters for gender, seeking, age and city; sort by online time / sessions / recently seen |
| **Profile** | total online, sessions, typical hours, personal weekday × hour heatmap, sessions-by-day timeline, session list, "Open on Elmonium ↗" link (only when `ELM_SITE_URL` is set) |
| **Data** | what is stored, and downloads: `profiles.csv`, `sessions.csv` (30 days / 90 days / all) and the full database (`.sqlite`) |

All views share the period (24 h, 7/30/90 days, all), gender and country filters. Every chart has a **Table** view;
the dashboard supports dark mode and phone screens down to 320 px. The top bar shows the signed-in user and
**Sign out**.

The CSV files are UTF-8 with a BOM, so Excel shows Cyrillic names correctly. Text cells that start with `=`, `+`, `-`
or `@` get a leading apostrophe (`'`) in the CSV exports, so spreadsheet programs don't run them as formulas. The
database download is a consistent copy made with SQLite's backup API, named `elmonium-YYYY-MM-DD.sqlite`. **It
contains personal data about other people: keep it private.**

## Settings (`/opt/elm-online-tracker/.env`)

The wizard (`deploy/setup.sh`) writes this file (mode 600, owner `elm`) through `deploy/envfile.py`. To change a value
later, re-run the wizard, use `elmctl`, or `sudo nano /opt/elm-online-tracker/.env` followed by
`sudo systemctl restart elm-web`. A commented template is in [.env.example](.env.example).

| variable | default | meaning |
|---|---|---|
| `ELM_SITE_URL` | – (required) | base URL of the Elmonium section, ending with `/`, e.g. `https://www.site.example/section/` (only up to the section, without `screen/...` or `?query`; the collector appends `screen/online` and `screen/profile&uid=<uid>`). The collector refuses to run without it |
| `ELM_SITE_USERNAME` / `ELM_SITE_PASSWORD` | – (required) | your own Elmonium login |
| `ELM_ADMIN_USER` | `admin` | dashboard admin username |
| `ELM_ADMIN_PASSWORD_HASH` | – (required) | scrypt hash of the dashboard admin password (never the plaintext). Set by the wizard or `sudo elmctl admin-password` |
| `ELM_SECRET_KEY` | generated | 64 hex characters that sign session cookies. Generated by the wizard / `install.sh` if missing |
| `ELM_SESSION_HOURS` | `12` | how long a normal sign-in lasts; "Keep me signed in" lasts 30 days |
| `ELM_COOKIE_SECURE` | `false` | `true` only if the dashboard is served over https (Tailscale/LAN access is plain http) |
| `ELM_WEB_HOST` | `0.0.0.0` | `0.0.0.0` = all interfaces (home network + Tailscale, restricted by ufw); `127.0.0.1` = this machine only |
| `ELM_WEB_PORT` | `8080` | dashboard port |
| `ELM_INTERVAL_MINUTES` | `60` | collection interval: 5 10 15 20 30 60 120 180 240 360 480 720 1440. Set with `sudo elmctl interval <min>` |
| `ELM_PAUSED` | `false` | the off switch: `true` = never contact Elmonium. Set with `sudo elmctl pause` / `resume` |
| `ELM_TIMEZONE` | `Europe/Sofia` | used for local hour/weekday |
| `ELM_DB_PATH` / `ELM_COOKIE_PATH` | `data/…` | keep both under `data/`: the service may only write there and the backup expects `data/elm.sqlite` |
| `ELM_BACKUP_DIR` | unset | extra daily backup folder on an external disk (e.g. `/mnt/elm-backup/elm-backups`); skipped when the disk is not mounted |
| `ELM_FILTER_PARAMS` | `selGender=&selCountry=` | Elmonium filter fields, e.g. `selCountry=21`, `selGender=2`, `selFromAge=25&selToAge=45` |
| `ELM_MAX_PAGES` | `60` | safety cap (× 20 profiles) |
| `ELM_START_JITTER_SECONDS` | `60` | random delay before each run |
| `ELM_WEB_ALLOW_NO_AUTH` | unset | `1` = no login at all. **Local demo only**; the web server prints a warning |

`ELM_WEB_USER` / `ELM_WEB_PASSWORD` (the old HTTP Basic auth) are gone. When the wizard runs in update mode and finds
an old plaintext `ELM_WEB_PASSWORD`, it converts it into `ELM_ADMIN_PASSWORD_HASH` and deletes the plaintext.

## Security model

- **Login page, no HTTP Basic auth.** Only the SPA shell, static assets, `GET /healthz` (returns `{"ok":true}`, no
  data), `POST /api/login` and `GET /api/me` are public. Every other `/api/*` route needs a valid session, otherwise
  `401 {"error":"login required"}` and the SPA shows the sign-in page, returning to the same page afterwards.
- **Hashed admin password.** Only an scrypt hash (`scrypt$32768$8$1$<salt>$<hash>`, 16-byte salt, 32-byte key) is
  stored, created by `elm_tracker/passwords.py` (stdlib only). Verification is constant-time and runs even for an
  unknown username, so timing does not reveal valid names.
- **Sessions.** Flask signed cookie `elmonium_session`: HttpOnly, SameSite=Strict, Secure when
  `ELM_COOKIE_SECURE=true`, lifetime `ELM_SESSION_HOURS` (or 30 days with "Keep me signed in"). The session is cleared
  before each login (no fixation) and carries a fingerprint of the password hash, so **changing the admin password
  signs out every existing session**.
- **Lockout.** 5 failed sign-ins from one IP within 15 minutes lock that IP out for 15 minutes
  (`429`, "Too many attempts. Try again in N minutes."); a global cap of 50 failures per 15 minutes protects against
  attempts from many addresses. Counters are in memory and reset when `elm-web` restarts.
- **CSRF.** `POST /api/login` and `POST /api/logout` require a JSON body and the header
  `X-Requested-With: elmonium`; together with SameSite=Strict this blocks cross-site form posts.
- **Fail closed.** If `ELM_ADMIN_PASSWORD_HASH` or `ELM_SECRET_KEY` is missing, the web server refuses to start, and
  any running instance answers `503 "Admin login not configured: run sudo elmctl admin-password"` for every API call.
  The only way to run without a login is the explicit `ELM_WEB_ALLOW_NO_AUTH=1` demo switch.
- **Headers.** Strict Content-Security-Policy (`default-src 'self'`, no inline scripts) and the usual hardening
  headers; downloads are sent as attachments with `Cache-Control: no-store`.
- **Network.** The wizard enables **ufw**: SSH, plus port 8080 only from your home subnet and from the `tailscale0`
  interface. Remote access goes through **Tailscale**; never port-forward 8080 on your router.
- **Secrets only in `/opt/elm-online-tracker/.env`** (mode 600, owner `elm`). The wizard and `elmctl` read passwords
  without echo and pass them on stdin, never in command lines, logs or the `~/elmonium` checkout. `.env` is in
  `.gitignore`. Elmonium's session cookie is cached in `data/cookies.lwp`, so the collector signs in only when that
  session expires.
- **Login backoff for Elmonium:** after 3 failed Elmonium logins in a row the collector stops trying for 6 hours, so a
  changed password does not get your account locked.
- **Responsible use.** Elmonium's terms probably forbid automated access, so your account could be banned. The data
  is personal data about other people: keep it on the box, for personal use only, and never share or publish it.

## Operating it: `elmctl`

Run on the Lenovo (details in [INSTALL.md](INSTALL.md)):

```bash
sudo elmctl status              # paused or active, interval, next and last runs
sudo elmctl pause               # the off switch: stops the timer and any run in progress, survives reboots
sudo elmctl resume              # collect again
sudo elmctl interval 30         # 5 10 15 20 30 60 120 180 240 360 480 720 1440 minutes (default 60)
sudo elmctl run                 # one snapshot now (refused while paused)
sudo elmctl admin-password      # change the dashboard admin user/password (signs everyone out)
sudo elmctl doctor              # health check: services, .env keys present (values never printed), /healthz
sudo elmctl apply               # rewrite the systemd timer from .env
sudo elmctl update              # how to update the code
```

`elmctl` writes the timer from `ELM_PAUSED` / `ELM_INTERVAL_MINUTES`, so don't edit the timer file by hand. While
paused, the dashboard shows a *Collection paused* banner.

Install and update (full guide: [INSTALL.md](INSTALL.md)):

```bash
git clone -c core.sshCommand="ssh -i ~/.ssh/elmonium_deploy -o IdentitiesOnly=yes" \
    git@github.com:tortod/elmonium.git ~/elmonium
cd ~/elmonium && sudo bash deploy/setup.sh                       # first install: the wizard
cd ~/elmonium && git pull && sudo bash deploy/setup.sh --update  # later: keeps settings and data
```

**Backups:** `elm-backup.timer` keeps 7 rolling daily copies in `data/backups/`, plus the newest 60 dated copies in
`ELM_BACKUP_DIR` on the external disk when it is set and mounted. **Retention:** run
`python -m elm_tracker.report prune --keep-days 365` from time to time.

### Command-line reports

`/opt/elm-online-tracker` belongs to the `elm` user (mode 750). Add this function to `~/.bashrc` on the Lenovo, then
`source ~/.bashrc`:

```bash
elm() { sudo -u elm sh -c 'cd /opt/elm-online-tracker && exec .venv/bin/python -m elm_tracker.report "$@"' elm "$@"; }
```
```bash
elm summary
elm hours --days 7
elm top --days 30 --gender F
elm profile <uid>
elm export-sessions /tmp/s.csv
```

## Local development

Requirements: Python 3.12+ and Node.js (only for the frontend). The Lenovo never needs Node: the built frontend is
committed in `elm_tracker/web_static/`.

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m elm_tracker.demo data/demo.sqlite          # fictional demo data, never contacts Elmonium
```

Run the dashboard without a login (demo only):

```bash
ELM_DB_PATH=data/demo.sqlite ELM_WEB_HOST=127.0.0.1 ELM_WEB_ALLOW_NO_AUTH=1 python -m elm_tracker.web
# http://localhost:8080
```

Or with the real sign-in page (the password is typed hidden and passed on stdin):

```bash
read -rsp 'Admin password: ' PW; echo
export ELM_ADMIN_PASSWORD_HASH="$(printf '%s\n' "$PW" | python -m elm_tracker.passwords hash)"; unset PW
export ELM_SECRET_KEY="$(python -m elm_tracker.passwords secret)"
ELM_DB_PATH=data/demo.sqlite ELM_WEB_HOST=127.0.0.1 python -m elm_tracker.web   # sign in as "admin"
```

Frontend with hot reload (start the Python server above first):

```bash
cd frontend && npm install
npm run dev          # http://localhost:5173, proxies /api to the Python server on :8080
npm run typecheck
npm run build        # type-check + build into elm_tracker/web_static/ (commit the result)
```

### Tests

```bash
python -m pytest -q                   # parser, scraper, aggregates, web API, auth, envfile
cd frontend && npm run typecheck
```

Tests use synthetic HTML with Elmonium's markup and the placeholder `https://site.example/`; they never touch the
network. Before committing, check that the Elmonium website's real name appears nowhere (`git grep -niI` for it, plus
the built `elm_tracker/web_static/`). Never commit `.env`, HAR files or cookie files: they contain passwords and
sessions.

## Project layout

```
elm_tracker/
  scraper.py        collector entry point: sign-in, paging, storing a snapshot (reads ELM_SITE_URL)
  parser.py         HTML → profile cards
  db.py             SQLite schema, migrations, incremental aggregates
  report.py         command-line reports, CSV export, prune
  web.py            Flask/waitress JSON API, login, sessions, exports, security headers
  passwords.py      scrypt hash/verify + CLI (hash from stdin, secret key)
  demo.py           fictional demo database
  web_static/       built SPA (generated by `npm run build`, committed)
frontend/
  src/App.tsx       shell, routing, sign-in state, top bar
  src/api.ts        fetch wrapper (same-origin cookies, CSRF header, 401 → login)
  src/views/        Login, Overview, People, Profile, Data
  src/components/   charts, heatmap, timeline, UI parts
deploy/
  setup.sh          12-step setup wizard (first install and --update)
  install.sh        installs into /opt/elm-online-tracker, venv, systemd units
  envfile.py        safe .env editing (get / set from stdin / has / unset; atomic, mode 600)
  elmctl            control tool (installed as /usr/local/bin/elmctl)
  elm-tracker.*     collector service + timer
  elm-web.service   dashboard
  elm-backup*       daily backup service, timer and script
tests/              pytest suite
.env.example        settings template
INSTALL.md          owner-facing installation guide
```
