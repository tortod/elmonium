#!/usr/bin/env bash
# Install / update Elmonium on Ubuntu/Debian into /opt/elm-online-tracker.
#
# Normally you do NOT run this yourself - the wizard does:   sudo bash deploy/setup.sh
# Standalone use (advanced):  sudo bash deploy/install.sh [--src DIR] [--skip-apt] [--from-setup]
#   --src DIR      the checkout to install from (default: the folder this script lives in, one level up)
#   --skip-apt     do not apt-get install the system packages (the wizard already did)
#   --from-setup   called by setup.sh: no final banner (secrets are never printed in any mode)
# Safe to re-run: keeps /opt/elm-online-tracker/.env and data/, updates code, dependencies and services.
set -euo pipefail
# Never leave root-owned __pycache__ folders in the owner's checkout.
export PYTHONDONTWRITEBYTECODE=1
APP=${ELM_APP:-/opt/elm-online-tracker}
SRC=""
SKIP_APT=0
FROM_SETUP=0

while [ $# -gt 0 ]; do
  case "$1" in
    --src) [ -n "${2:-}" ] || { echo "install.sh: --src needs a folder" >&2; exit 2; }; SRC=$2; shift 2 ;;
    --src=*) SRC=${1#--src=}; shift ;;
    --skip-apt) SKIP_APT=1; shift ;;
    --from-setup) FROM_SETUP=1; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $1 (see --help)" >&2; exit 2 ;;
  esac
done

trap 'echo "install.sh: FAILED at line $LINENO while running: $BASH_COMMAND" >&2' ERR
[ "$(id -u)" -eq 0 ] || { echo "install.sh: run with sudo" >&2; exit 1; }
[ -n "$SRC" ] || SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SRC=$(cd "$SRC" && pwd)
[ -f "$SRC/elm_tracker/scraper.py" ] && [ -f "$SRC/requirements.txt" ] \
  || { echo "install.sh: $SRC does not look like the Elmonium checkout (~/elmonium)" >&2; exit 1; }
[ -f "$SRC/elm_tracker/web_static/index.html" ] \
  || { echo "install.sh: $SRC/elm_tracker/web_static/index.html is missing (incomplete checkout?)" >&2; exit 1; }
# Every /static/... file that index.html links must exist, or the browser shows a blank page.
for ref in $(grep -oE '(src|href)="/static/[^"?#]+' "$SRC/elm_tracker/web_static/index.html" | sed 's/^[a-z]*="\/static\///' || true); do
  [ -f "$SRC/elm_tracker/web_static/$ref" ] \
    || { echo "install.sh: dashboard files incomplete ($ref is missing) - update the checkout: git pull" >&2; exit 1; }
done
[ "$(readlink -f "$SRC")" != "$(readlink -f "$APP" 2>/dev/null || echo "$APP")" ] \
  || { echo "install.sh: the checkout must not be $APP itself - clone it into your home folder" >&2; exit 1; }

ENVPY="$SRC/deploy/envfile.py"
getenv() { python3 "$ENVPY" get "$APP/.env" "$1"; }
setenv() { printf '%s' "$2" | python3 "$ENVPY" set "$APP/.env" "$1"; }

if [ "$SKIP_APT" -eq 0 ]; then
  echo "Installing system packages (waits if Ubuntu is busy installing updates)..."
  apt-get -o DPkg::Lock::Timeout=600 update -y
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 install -y \
    python3-venv sqlite3 rsync openssl curl ca-certificates
fi
id elm >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin elm

echo "Copying the program to $APP ..."
mkdir -p "$APP/data"
rsync -a --delete --exclude .venv --exclude /data --exclude '/.env' --exclude '/.install-source' --exclude '*.har' \
  --exclude .git --exclude __pycache__ --exclude .pytest_cache --exclude 'frontend/node_modules' "$SRC/" "$APP/"

# Settings: the wizard writes $APP/.env before calling us. Old route: move ./.env from the checkout on first install,
# so no plaintext copy is left behind.
if [ ! -f "$APP/.env" ]; then
  if [ -f "$SRC/.env" ]; then
    install -m 600 "$SRC/.env" "$APP/.env" && rm -f "$SRC/.env"
    echo "Note: $SRC/.env moved to $APP/.env and deleted there. Change settings with: sudo bash deploy/setup.sh"
  else
    install -m 600 "$SRC/.env.example" "$APP/.env"
  fi
elif [ -f "$SRC/.env" ]; then
  echo "Note: $APP/.env already exists, so $SRC/.env was NOT used. Delete it: rm $SRC/.env"
fi
chmod 600 "$APP/.env"

python3 "$ENVPY" has "$APP/.env" ELM_INTERVAL_MINUTES || setenv ELM_INTERVAL_MINUTES 60
python3 "$ENVPY" has "$APP/.env" ELM_PAUSED || setenv ELM_PAUSED false
[ -n "$(getenv ELM_ADMIN_USER)" ] || setenv ELM_ADMIN_USER admin
# Key that signs the dashboard's session cookies: create one if missing. It is piped straight into the file
# (never printed, never on a command line).
if [ -z "$(getenv ELM_SECRET_KEY)" ]; then
  (cd "$SRC" && python3 -B -m elm_tracker.passwords secret 2>/dev/null || python3 -c 'import secrets; print(secrets.token_hex(32))') \
    | python3 "$ENVPY" set "$APP/.env" ELM_SECRET_KEY
fi

# Time zone: honour ELM_TIMEZONE from .env (the wizard asks for it).
TZ_WANTED=$(getenv ELM_TIMEZONE)
if [ -n "$TZ_WANTED" ] && [ "$(timedatectl show -p Timezone --value 2>/dev/null || true)" != "$TZ_WANTED" ]; then
  timedatectl set-timezone "$TZ_WANTED" || echo "Warning: could not set the system time zone to $TZ_WANTED"
fi

echo "Setting up Python packages (1-3 minutes on the first install)..."
if [ ! -x "$APP/.venv/bin/python" ]; then
  python3 -m venv "$APP/.venv" || { echo "install.sh: python3 -m venv failed - install it: sudo apt install python3-venv" >&2; exit 1; }
fi
"$APP/.venv/bin/pip" install -q --disable-pip-version-check --upgrade pip
"$APP/.venv/bin/pip" install -q --disable-pip-version-check -r "$APP/requirements.txt"

# Old installs kept the dashboard password in plain text (ELM_WEB_PASSWORD). Convert it to a hash once, then
# remove it. The password only travels through pipes.
if [ -z "$(getenv ELM_ADMIN_PASSWORD_HASH)" ] && [ -n "$(getenv ELM_WEB_PASSWORD)" ]; then
  if HASH=$(getenv ELM_WEB_PASSWORD | (cd "$APP" && "$APP/.venv/bin/python" -B -m elm_tracker.passwords hash)) \
      && [ "${HASH#scrypt\$}" != "$HASH" ]; then
    printf '%s' "$HASH" | python3 "$ENVPY" set "$APP/.env" ELM_ADMIN_PASSWORD_HASH
    OLD_USER=$(getenv ELM_WEB_USER)
    [ -z "$OLD_USER" ] || setenv ELM_ADMIN_USER "$OLD_USER"
    echo "Note: the old dashboard password was converted to a secure hash (same password as before)."
  else
    echo "Warning: could not convert the old dashboard password - set a new one: sudo elmctl admin-password"
  fi
  unset HASH OLD_USER
fi
if [ -n "$(getenv ELM_ADMIN_PASSWORD_HASH)" ]; then
  for k in ELM_WEB_USER ELM_WEB_PASSWORD; do
    if python3 "$ENVPY" has "$APP/.env" "$k"; then
      python3 "$ENVPY" unset "$APP/.env" "$k" 2>/dev/null || sed -i -E "/^[[:space:]]*(export[[:space:]]+)?$k[[:space:]]*=/d" "$APP/.env"
    fi
  done
fi

printf '%s\n' "$SRC" > "$APP/.install-source"
# Code and Python environment belong to root (read-only for the service user elm): root later runs these files
# (elmctl -> deploy/envfile.py, .venv/bin/python), so elm must not be able to change them. elm owns only data/ and .env.
chown -R root:elm "$APP"
find "$APP" -path "$APP/data" -prune -o -exec chmod u=rwX,g=rX,o= {} +
chown -R elm:elm "$APP/data" "$APP/.env"
chmod 750 "$APP"; chmod 600 "$APP/.env"; chmod 700 "$APP/data"

install -m 755 "$SRC/deploy/elmctl" /usr/local/bin/elmctl
install -m 755 "$SRC/deploy/elm-backup" /usr/local/bin/elm-backup
install -m 644 "$SRC/deploy/elm-tracker.service" "$SRC/deploy/elm-backup.service" "$SRC/deploy/elm-backup.timer" \
  "$SRC/deploy/elm-web.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now elm-backup.timer
systemctl enable elm-web.service
# The dashboard refuses to start without an admin password hash (fail-closed); do not leave it crash-looping.
if [ -n "$(getenv ELM_ADMIN_PASSWORD_HASH)" ]; then
  systemctl restart elm-web.service
else
  systemctl stop elm-web.service 2>/dev/null || true
  echo "Note: no dashboard admin password yet. Set one with:  sudo elmctl admin-password"
fi
/usr/local/bin/elmctl apply   # writes elm-tracker.timer from ELM_INTERVAL_MINUTES, honours ELM_PAUSED

if [ "$FROM_SETUP" -eq 0 ]; then
  IP=$(hostname -I 2>/dev/null | awk '{print $1}' || true)
  PORT=$(getenv ELM_WEB_PORT); PORT=${PORT:-8080}
  echo
  echo "Installed."
  echo "  Check everything:          sudo elmctl doctor"
  echo "  Test one snapshot now:     sudo elmctl run"
  echo "  Dashboard (home network):  http://${IP:-<this-computer>}:$PORT   (sign in as $(getenv ELM_ADMIN_USER))"
  echo "  Change the admin password: sudo elmctl admin-password"
  echo "  Control:                   sudo elmctl status | pause | resume | interval <minutes> | run"
fi
