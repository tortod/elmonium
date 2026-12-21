#!/usr/bin/env bash
# setup.sh - step-by-step installation wizard for Elmonium on Ubuntu (22.04 / 24.04).
#
#   First time:   cd ~/elmonium && sudo bash deploy/setup.sh
#   Update:       cd ~/elmonium && git pull && sudo bash deploy/setup.sh --update
#   Help:         sudo bash deploy/setup.sh --help
#
# Interactive: asks a few questions (Enter accepts the [default]), explains every step and prints a "How to fix"
# line for anything that goes wrong. Safe to run again at any time: it offers to keep your existing settings.
# --update does not ask anything: keeps /opt/elm-online-tracker/.env (converting an old plaintext dashboard password
# into a hash), reinstalls code / Python packages / services, restarts them and runs 'elmctl doctor'.
# Passwords are typed hidden, never shown on screen (except a generated admin password, once, at the end),
# never put on a command line and never written to the transcript /var/log/elm-setup.log. The admin password is
# stored only as a scrypt hash (ELM_ADMIN_PASSWORD_HASH).
set -Eeuo pipefail
# Python must not leave root-owned __pycache__ folders in the owner's checkout (~/elmonium).
export PYTHONDONTWRITEBYTECODE=1

APP=${ELM_APP:-/opt/elm-online-tracker}
ENV_FILE="$APP/.env"
LOG_FILE=${ELM_SETUP_LOG:-/var/log/elm-setup.log}
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SRC=$(cd "$SCRIPT_DIR/.." && pwd)
ENVPY="$SCRIPT_DIR/envfile.py"
ELMCTL=${ELM_ELMCTL:-/usr/local/bin/elmctl}
ZONEINFO=${ELM_ZONEINFO:-/usr/share/zoneinfo}
ALLOWED_INTERVALS="5 10 15 20 30 60 120 180 240 360 480 720 1440"
SLEEP_TARGETS="sleep.target suspend.target hibernate.target hybrid-sleep.target"
PACKAGES="python3-venv python3-pip sqlite3 rsync openssl curl ca-certificates ufw unattended-upgrades"
BACKUP_MNT=${ELM_BACKUP_MNT:-/mnt/elm-backup}
FSTAB=${ELM_FSTAB:-/etc/fstab}
FSTAB_MARK="# elm-online-tracker backup disk (added by deploy/setup.sh)"
APT_OPTS=(-o DPkg::Lock::Timeout=900)

MODE=install          # install | update
STEP=0
TOTAL=12
FAILS=0
ANSWER=""
GENERATED_PW=""       # shown on screen right away and in the final summary, never logged
PW_HASH=""
ADMIN_PW=""           # admin password typed / generated / migrated in this run (memory only, for the login test)
TS_IP=""
TS_NAME=""
COLLECT_RESULT="not tested"
TMPD=""

if [ -t 1 ] && [ "${TERM:-dumb}" != "dumb" ]; then
  C_OK=$'\e[32m'; C_WARN=$'\e[33m'; C_BAD=$'\e[31m'; C_B=$'\e[1m'; C_0=$'\e[0m'
else
  C_OK=""; C_WARN=""; C_BAD=""; C_B=""; C_0=""
fi

# ------------------------------------------------------------------ output + transcript

log() {
  [ -n "$LOG_FILE" ] || return 0
  printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG_FILE" 2>/dev/null || true
}
say()  { printf '%s\n' "$*"; log "$*"; }
info() { printf '    %s\n' "$*"; log "    $*"; }
step() {
  STEP=$((STEP + 1))
  printf '\n%s[%d/%d] %s%s\n' "$C_B" "$STEP" "$TOTAL" "$1" "$C_0"
  log "[$STEP/$TOTAL] $1"
}
ok()   { printf '  %s✓%s %s\n' "$C_OK" "$C_0" "$1"; log "  OK   $1"; }
warn() {
  printf '  %s!%s %s\n' "$C_WARN" "$C_0" "$1"; log "  WARN $1"
  if [ -n "${2:-}" ]; then printf '      How to fix: %s\n' "$2"; log "       fix: $2"; fi
}
fail() {
  FAILS=$((FAILS + 1))
  printf '  %s✗%s %s\n' "$C_BAD" "$C_0" "$1"; log "  FAIL $1"
  if [ -n "${2:-}" ]; then printf '      How to fix: %s\n' "$2"; log "       fix: $2"; fi
}
resume_hint() {
  printf '\n  When that is fixed, just run the wizard again - it continues safely:\n'
  printf '      cd %s && sudo bash deploy/setup.sh\n' "$SRC"
  [ ! -w "$LOG_FILE" ] || printf '  Full transcript: %s\n' "$LOG_FILE"
}
# A generated admin password is shown when it is created; repeat it if the wizard stops before the summary.
remind_generated_pw() {
  [ -n "$GENERATED_PW" ] || return 0
  printf '\n  %sYour new dashboard admin password (already saved as a hash):%s %s\n' "$C_B" "$C_0" "$GENERATED_PW"
  printf '  Keep it in a password manager. Forgot it? Set a new one with: sudo elmctl admin-password\n'
}
die() { fail "$1" "${2:-}"; remind_generated_pw; resume_hint; log "stopped: $1"; exit 1; }

# Run a command with its output going to the transcript only. Never pass secrets as arguments.
run_logged() {
  log "\$ $*"
  "$@" >> "${LOG_FILE:-/dev/null}" 2>&1 < /dev/null
}

show_log_tail() {
  [ -r "$LOG_FILE" ] || return 0
  printf '      Last lines of %s:\n' "$LOG_FILE"
  tail -n "${1:-12}" "$LOG_FILE" | sed 's/^/        /'
}

on_int() {
  trap - INT TERM
  stty echo 2>/dev/null || true
  printf '\n\n%sStopped (Ctrl-C).%s Nothing is left half-broken.\n' "$C_WARN" "$C_0"
  remind_generated_pw
  printf 'To continue, run the same command again:  cd %s && sudo bash deploy/setup.sh\n' "$SRC"
  log "interrupted by Ctrl-C at step $STEP"
  exit 130
}
on_err() {
  local rc=$? line=$1 cmd=$2
  [ "${BASH_SUBSHELL:-0}" -eq 0 ] || return 0
  trap - ERR
  stty echo 2>/dev/null || true
  fail "Unexpected problem (line $line, exit code $rc) while running: $cmd" \
    "this is probably a temporary hiccup (network, apt busy). Look at the transcript, then run the wizard again."
  show_log_tail 15
  remind_generated_pw
  resume_hint
  exit "$rc"
}
cleanup() { [ -z "$TMPD" ] || rm -rf "$TMPD"; }

# ------------------------------------------------------------------ prompts (answers come back in $ANSWER)

input_closed() { printf '\n' >&2; die "No answer could be read (input closed)." "run the wizard in a normal terminal / SSH window: sudo bash deploy/setup.sh"; }

trim() { local s=$1; s=${s#"${s%%[![:space:]]*}"}; s=${s%"${s##*[![:space:]]}"}; printf '%s' "$s"; }

# ask "question" [default]
ask() {
  local q=$1 def=${2:-} a
  if [ -n "$def" ]; then printf '  %s [%s]: ' "$q" "$def" >&2; else printf '  %s: ' "$q" >&2; fi
  IFS= read -r a || input_closed
  a=$(trim "$a")
  ANSWER=${a:-$def}
  log "  ? $q -> $ANSWER"
}

# ask_yes_no "question" Y|N   -> exit status 0 = yes, 1 = no
ask_yes_no() {
  local q=$1 def=${2:-Y} hint a
  case "$def" in [Yy]*) def=Y; hint="Y/n" ;; *) def=N; hint="y/N" ;; esac
  while :; do
    printf '  %s [%s]: ' "$q" "$hint" >&2
    IFS= read -r a || input_closed
    a=$(trim "$a"); a=${a:-$def}
    case "$a" in
      [Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа]) log "  ? $q -> yes"; return 0 ;;
      [Nn]|[Nn][Oo]|[Нн]|[Нн][Ее]) log "  ? $q -> no"; return 1 ;;
      *) printf '    Please answer y (yes) or n (no).\n' >&2 ;;
    esac
  done
}

# ask_secret "question" [allow_empty]  - typed twice, never echoed, never logged. Empty only if allow_empty=1.
ask_secret() {
  local q=$1 allow_empty=${2:-0} a b
  while :; do
    printf '  %s: ' "$q" >&2
    IFS= read -rs a || input_closed
    printf '\n' >&2
    if [ -z "$a" ]; then
      if [ "$allow_empty" = "1" ]; then ANSWER=""; log "  ? $q -> (Enter)"; return 0; fi
      printf '    It cannot be empty - please type it.\n' >&2; continue
    fi
    if ! secret_storable "$a"; then
      printf '    Sorry, this cannot be stored: it must be one line and must not contain ${...}.\n' >&2; continue
    fi
    printf '  Type it again to confirm: ' >&2
    IFS= read -rs b || input_closed
    printf '\n' >&2
    if [ "$a" = "$b" ]; then ANSWER=$a; log "  ? $q -> (hidden, not logged)"; return 0; fi
    printf '    The two entries did not match - please try again.\n' >&2
  done
}

secret_storable() { [[ $1 != *$'\n'* && $1 != *$'\r'* && ! $1 =~ \$\{[^}]*\} ]]; }

# ------------------------------------------------------------------ settings file helpers

envget() { [ -f "$ENV_FILE" ] || return 0; python3 "$ENVPY" get "$ENV_FILE" "$1"; }
env_has_value() { [ -n "$(envget "$1")" ]; }
env_paused() { case "$(envget ELM_PAUSED | tr '[:upper:]' '[:lower:]')" in 1|true|yes|on) return 0 ;; *) return 1 ;; esac; }
envset() {
  # value travels through a pipe from the printf builtin: never visible in ps / argv
  printf '%s' "$2" | python3 "$ENVPY" set "$ENV_FILE" "$1" \
    || die "Could not save $1 in $ENV_FILE." "check the disk is not full (df -h /) and run again"
  if id elm >/dev/null 2>&1; then chown elm:elm "$ENV_FILE" 2>/dev/null || true; fi
  chmod 600 "$ENV_FILE"
}
envunset() {
  [ -f "$ENV_FILE" ] || return 0
  python3 "$ENVPY" unset "$ENV_FILE" "$1" \
    || die "Could not remove $1 from $ENV_FILE." "check the disk is not full (df -h /) and run again"
}

# hash_password "plaintext" -> scrypt hash in $PW_HASH. The password travels on stdin (printf builtin), never in argv.
hash_password() {
  PW_HASH=$(printf '%s\n' "$1" | (cd "$SRC" && python3 -B -m elm_tracker.passwords hash) 2>/dev/null) || PW_HASH=""
  [[ $PW_HASH == scrypt\$* ]] || die "Could not create the admin password hash." \
    "the program files may be incomplete: cd $SRC && git pull ; then run the wizard again"
}

new_secret_key() {
  local k
  k=$(cd "$SRC" && python3 -B -m elm_tracker.passwords secret 2>/dev/null) || k=""
  valid_secret_key "$k" || k=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  printf '%s' "$k"
}

# ELM_SECRET_KEY signs the sign-in cookies. Created once; changing it signs everybody out.
ensure_secret_key() {
  if valid_secret_key "$(envget ELM_SECRET_KEY)"; then return 0; fi
  envset ELM_SECRET_KEY "$(new_secret_key)"
  ok "created a new random secret key for the sign-in cookies"
}

set_admin_password() {   # set_admin_password "plaintext"  -> stores only the hash
  hash_password "$1"
  envset ELM_ADMIN_PASSWORD_HASH "$PW_HASH"
  PW_HASH=""
  ADMIN_PW=$1
}

# Old installations protected the dashboard with ELM_WEB_USER / ELM_WEB_PASSWORD (plaintext, HTTP Basic auth).
# Convert that password into ELM_ADMIN_PASSWORD_HASH and remove the plaintext.
migrate_old_login() {
  local old_user old_pw
  python3 "$ENVPY" has "$ENV_FILE" ELM_WEB_PASSWORD || python3 "$ENVPY" has "$ENV_FILE" ELM_WEB_USER || return 0
  old_user=$(envget ELM_WEB_USER); old_pw=$(envget ELM_WEB_PASSWORD)
  if [ -z "$(envget ELM_ADMIN_PASSWORD_HASH)" ] && [ -n "$old_pw" ]; then
    set_admin_password "$old_pw"
    [ -n "$(envget ELM_ADMIN_USER)" ] || envset ELM_ADMIN_USER "${old_user:-admin}"
    ok "converted the old dashboard password into a secure hash (same user and password as before)"
  fi
  old_pw=""
  envunset ELM_WEB_PASSWORD
  envunset ELM_WEB_USER
  ok "removed the old plaintext dashboard login from $ENV_FILE"
}

# ------------------------------------------------------------------ pure helpers (unit-tested on Windows)

valid_interval() {
  [[ ${1:-} =~ ^[0-9]+$ ]] || return 1
  case " $ALLOWED_INTERVALS " in *" $1 "*) return 0 ;; *) return 1 ;; esac
}

valid_timezone() {
  [[ ${1:-} =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ ]] || return 1
  [ -f "$ZONEINFO/$1" ]
}

# Same rule as 'elmctl admin-password': 1-64 of A-Z a-z 0-9 . _ @ -
valid_admin_user() { [[ ${1:-} =~ ^[A-Za-z0-9._@-]{1,64}$ ]]; }

valid_admin_password() { [ "${#1}" -ge 10 ] && secret_storable "$1"; }

valid_secret_key() { [[ ${1:-} =~ ^[0-9a-f]{64}$ ]]; }

# normalize_site_url URL -> prints the base address of the section with a trailing '/'; status 1 if it is not an
# http(s) address. Drops '#fragment' and '?query' and everything from a '/screen/...' page onwards, so an address
# copied from the browser while on a page inside the section still gives the section's base address.
normalize_site_url() {
  local u=${1:-}
  [[ $u =~ ^https?://[A-Za-z0-9.-]+(:[0-9]+)?([/?#][^[:space:]]*)?$ ]] || return 1
  secret_storable "$u" || return 1
  u=${u%%#*}; u=${u%%\?*}
  # cut '/screen...' only in the path (never in the host name), like elm_tracker.scraper.normalize_site_url
  local origin path
  [[ $u =~ ^(https?://[^/]+)(.*)$ ]] && { origin=${BASH_REMATCH[1]}; path=${BASH_REMATCH[2]}; }
  case "$path" in */screen|*/screen/*|*/screen\&*) path=${path%%/screen*} ;; esac
  u="$origin$path"
  case "$u" in */) ;; *) u="$u/" ;; esac
  printf '%s\n' "$u"
}

# placeholder_site_url URL -> status 0 for the example address from .env.example / the docs (*.example host).
placeholder_site_url() {
  local h=${1#*://}; h=${h%%[/:?#]*}; h=$(printf '%s' "$h" | tr '[:upper:]' '[:lower:]')
  case "$h" in example|*.example|site.example) return 0 ;; *) return 1 ;; esac
}

# The Elmonium address as stored, or empty when it is missing or still the example placeholder.
site_url() { local u; u=$(envget ELM_SITE_URL); placeholder_site_url "$u" || printf '%s' "$u"; }

# login_json: reads "username\npassword" on stdin, prints the JSON body for POST /api/login (nothing in argv).
login_json() {
  python3 -c 'import json, sys
data = sys.stdin.buffer.read().decode("utf-8")
user, _, pw = data.partition("\n")
sys.stdout.write(json.dumps({"username": user, "password": pw, "remember": False}))'
}

# cidr_network 192.168.1.23/24 -> 192.168.1.0/24
cidr_network() {
  local addr=${1%/*} pfx=${1#*/} a b c d n mask
  [[ $1 == */* ]] || return 1
  [[ $addr =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  a=${BASH_REMATCH[1]}; b=${BASH_REMATCH[2]}; c=${BASH_REMATCH[3]}; d=${BASH_REMATCH[4]}
  [[ $pfx =~ ^[0-9]{1,2}$ ]] && [ "$pfx" -le 32 ] || return 1
  [ "$a" -le 255 ] && [ "$b" -le 255 ] && [ "$c" -le 255 ] && [ "$d" -le 255 ] || return 1
  n=$(( (a << 24) | (b << 16) | (c << 8) | d ))
  if [ "$pfx" -eq 0 ]; then mask=0; else mask=$(( (0xFFFFFFFF << (32 - pfx)) & 0xFFFFFFFF )); fi
  n=$(( n & mask ))
  printf '%d.%d.%d.%d/%d\n' $(( (n >> 24) & 255 )) $(( (n >> 16) & 255 )) $(( (n >> 8) & 255 )) $(( n & 255 )) "$pfx"
}

# Reads 'ip -o -4 addr show' lines on stdin, prints "interface address/prefix" for real LAN interfaces.
parse_ip_addrs() {
  local idx ifname fam cidr rest
  while read -r idx ifname fam cidr rest; do
    [ "$fam" = "inet" ] || continue
    case "$ifname" in lo|tailscale*|docker*|br-*|veth*|virbr*|lxc*|lxd*|wg*|zt*|tun*|tap*) continue ;; esac
    case "$rest" in *"scope host"*) continue ;; esac
    case "$cidr" in 169.254.*) continue ;; esac   # link-local: no DHCP answer, not reachable from the laptop
    printf '%s %s\n' "$ifname" "$cidr"
  done
}

lan_addrs()   { ip -o -4 addr show 2>/dev/null | parse_ip_addrs || true; }
lan_ips()     { lan_addrs | while read -r _ c; do printf '%s\n' "${c%/*}"; done; }
lan_subnets() {   # never wider than /8, never link-local
  lan_addrs | while read -r _ c; do
    case "$c" in 169.254.*) continue ;; esac
    [ "${c#*/}" -ge 8 ] 2>/dev/null || continue
    cidr_network "$c" || true
  done | sort -u
}

# value of KEY="..." in one 'lsblk -P' line
lsblk_field() {
  local re=" $2=\"([^\"]*)\""
  if [[ " $1" =~ $re ]]; then printf '%s' "${BASH_REMATCH[1]}"; fi
}

# Reads 'lsblk -P -p -o NAME,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT,TRAN,UUID,PKNAME' on stdin.
# $1 = system disks (space separated, e.g. "/dev/sda"). Prints one TAB-separated line per partition that is NOT on a
# system disk, fields separated by \037 (unit separator - empty fields survive 'read'):
#   dev fstype uuid size label mountpoint tran usable(1|0) note
parse_lsblk_candidates() {
  local sysdisks=" ${1:-} " line name type size fstype label mnt tran uuid pk root rtran usable note
  local -a lines=()
  local -A disk_tran=()
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    lines+=("$line")
    if [ "$(lsblk_field "$line" TYPE)" = "disk" ]; then
      disk_tran[$(lsblk_field "$line" NAME)]=$(lsblk_field "$line" TRAN)
    fi
  done
  for line in "${lines[@]+"${lines[@]}"}"; do
    name=$(lsblk_field "$line" NAME); type=$(lsblk_field "$line" TYPE)
    fstype=$(lsblk_field "$line" FSTYPE); pk=$(lsblk_field "$line" PKNAME)
    case "$type" in
      part) [ -n "$pk" ] || continue; root=$pk ;;
      disk) [ -n "$fstype" ] || continue; root=$name ;;   # whole-disk filesystem without partitions
      *) continue ;;
    esac
    case "$sysdisks" in *" $root "*) continue ;; esac
    size=$(lsblk_field "$line" SIZE); label=$(lsblk_field "$line" LABEL); mnt=$(lsblk_field "$line" MOUNTPOINT)
    uuid=$(lsblk_field "$line" UUID)
    rtran=${disk_tran[$root]-}; tran=${rtran:-$(lsblk_field "$line" TRAN)}
    usable=1; note=""
    case "$fstype" in
      ext4|ntfs|ntfs3|exfat) ;;
      "") usable=0; note="no file system (this wizard never formats disks)" ;;
      *) usable=0; note="file system $fstype is not supported (ext4, NTFS or exFAT only)" ;;
    esac
    if [ "$usable" = 1 ] && [ -z "$uuid" ]; then usable=0; note="no UUID"; fi
    case "$mnt" in /|/boot|/boot/*|/home|/usr|/var|\[SWAP\]) usable=0; note="used by the system" ;; esac
    printf '%s\037%s\037%s\037%s\037%s\037%s\037%s\037%s\037%s\n' "$name" "$fstype" "$uuid" "$size" "$label" "$mnt" "${tran:-?}" \
      "$usable" "$note"
  done
}

# Disks (e.g. /dev/sda, /dev/nvme0n1) that hold /, /boot or /boot/efi - also through LVM / encryption.
system_disks() {
  local mp src
  for mp in / /boot /boot/efi; do
    src=$(findmnt -n -o SOURCE "$mp" 2>/dev/null || true); src=${src%%\[*}
    [ -n "$src" ] || continue
    lsblk -n -r -p -s -o NAME,TYPE "$src" 2>/dev/null | awk '$2 == "disk" {print $1}' || true
  done | sort -u | tr '\n' ' '
}

# fstab line for the backup disk
fstab_line() {
  local uuid=$1 type=$2 uid=$3 gid=$4 opts="nofail,x-systemd.device-timeout=10s"
  case "$type" in
    ext4) opts="defaults,$opts" ;;
    *) opts="uid=$uid,gid=$gid,umask=077,$opts" ;;
  esac
  printf 'UUID=%s %s %s %s 0 0\n' "$uuid" "$BACKUP_MNT" "$type" "$opts"
}

# Copy of fstab without our previous entry (marker line and any line mounting $BACKUP_MNT).
fstab_without_ours() {
  awk -v mnt="$BACKUP_MNT" -v mark="$FSTAB_MARK" '$0 == mark {next} $1 !~ /^#/ && $2 == mnt {next} {print}' "$1"
}

parse_run_row() {   # "status|n_online|error" -> RUN_STATUS RUN_N RUN_ERR
  RUN_STATUS=""; RUN_N=""; RUN_ERR=""
  IFS='|' read -r RUN_STATUS RUN_N RUN_ERR <<< "$1" || true
}

box() {
  local w=0 l
  for l in "$@"; do [ "${#l}" -le "$w" ] || w=${#l}; done
  printf '+%s+\n' "$(printf '%*s' $((w + 2)) '' | tr ' ' '-')"
  for l in "$@"; do printf '| %s%*s |\n' "$l" $((w - ${#l})) ''; done
  printf '+%s+\n' "$(printf '%*s' $((w + 2)) '' | tr ' ' '-')"
}

# summary_lines <port> <admin user> <interval> <paused> <lan ips...>   (uses TS_IP, TS_NAME, GENERATED_PW, SHOW_PW)
summary_lines() {
  local port=$1 user=$2 interval=$3 paused=$4 ip
  shift 4
  SUMMARY=("Elmonium is installed." "")
  SUMMARY+=("Dashboard sign-in page - open in a browser:")
  for ip in "$@"; do SUMMARY+=("  at home:        http://$ip:$port"); done
  [ $# -gt 0 ] || SUMMARY+=("  at home:        (no network address found - run: hostname -I)")
  if [ -n "$TS_IP" ]; then
    SUMMARY+=("  from anywhere:  http://$TS_IP:$port   (Tailscale)")
    [ -z "$TS_NAME" ] || SUMMARY+=("                  http://$TS_NAME:$port")
  fi
  SUMMARY+=("Sign in with user $user")
  if [ -n "$GENERATED_PW" ]; then
    if [ "${SHOW_PW:-0}" = "1" ]; then SUMMARY+=("  password:       $GENERATED_PW   <- keep it in a password manager")
    else SUMMARY+=("  password:       (generated, shown on screen once)"); fi
  else
    SUMMARY+=("  password:       the admin password you chose")
    SUMMARY+=("  forgot it?      sudo elmctl admin-password")
  fi
  SUMMARY+=("  change it:      sudo elmctl admin-password")
  SUMMARY+=("")
  if [ "$paused" = "1" ]; then SUMMARY+=("Collection: PAUSED   (start: sudo elmctl resume)")
  else SUMMARY+=("Collection: every $interval minutes, automatically, also after a restart"); fi
  SUMMARY+=("" "Everyday commands (on the Lenovo, over SSH):")
  SUMMARY+=("  sudo elmctl doctor           check that everything works")
  SUMMARY+=("  sudo elmctl status           last snapshots, next run")
  SUMMARY+=("  sudo elmctl pause | resume   switch collection off / on")
  SUMMARY+=("  sudo elmctl interval 30      collect every 30 minutes")
  SUMMARY+=("Update to the newest version:")
  SUMMARY+=("  cd $SRC && git pull && sudo bash deploy/setup.sh --update")
  SUMMARY+=("Change settings: run this wizard again.   Transcript: $LOG_FILE")
}

# ------------------------------------------------------------------ steps

need_root() {
  if [ "$(id -u)" -ne 0 ]; then
    LOG_FILE=""
    die "This wizard needs administrator rights." "run it with sudo:  cd $SRC && sudo bash deploy/setup.sh"
  fi
  if [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = "root" ]; then
    LOG_FILE=""
    die "Please start the wizard from your normal user account with sudo (not as root)." \
      "log in as your normal user (the one you use for SSH), then: cd $SRC && sudo bash deploy/setup.sh"
  fi
}

init_log() {
  if ( umask 077; touch "$LOG_FILE" ) 2>/dev/null && chmod 600 "$LOG_FILE" 2>/dev/null; then
    log "===== setup.sh $MODE started by $SUDO_USER from $SRC ====="
  else
    LOG_FILE=""
  fi
}

# missing_static_files DIR -> status 1 (names in $MISSING_STATIC) if index.html links /static/... files that do not exist.
missing_static_files() {
  local dir=$1 ref
  MISSING_STATIC=""
  while IFS= read -r ref; do
    [ -n "$ref" ] || continue
    [ -f "$dir/${ref#/static/}" ] || MISSING_STATIC="$MISSING_STATIC ${ref#/static/}"
  done < <(grep -oE '(src|href)="/static/[^"?#]+' "$dir/index.html" 2>/dev/null | sed 's/^[a-z]*="//' || true)
  MISSING_STATIC=$(trim "$MISSING_STATIC")
  [ -z "$MISSING_STATIC" ]
}

# Older wizard versions ran Python as root inside the checkout and left root-owned __pycache__ folders there,
# which the owner cannot delete (rm -rf ~/elmonium). Remove them.
remove_root_pycache() {
  find "$SRC" -path "$SRC/.git" -prune -o -type d -name __pycache__ -user root -prune -exec rm -rf {} + 2>/dev/null || true
}

https_ok() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS -o /dev/null --max-time 15 "$1" >/dev/null 2>&1
  else
    python3 - "$1" >/dev/null 2>&1 <<'PY'
import sys, urllib.request
urllib.request.urlopen(sys.argv[1], timeout=15).read(1)
PY
  fi
}

step_preflight() {
  local os_id os_ver os_name avail_kb mem_kb h ntp synced
  step "Checking this computer"
  ok "running as administrator (sudo) for user $SUDO_USER"
  [ -f "$SRC/elm_tracker/scraper.py" ] && [ -f "$SRC/requirements.txt" ] && [ -f "$ENVPY" ] \
    || die "The program files next to this wizard are incomplete ($SRC)." \
      "clone the repository again: git clone ... ~/elmonium (see INSTALL.md), then run the wizard from there"
  [ -f "$SRC/elm_tracker/web_static/index.html" ] \
    || die "The dashboard files (elm_tracker/web_static) are missing in $SRC." "update the checkout: cd $SRC && git pull"
  missing_static_files "$SRC/elm_tracker/web_static" \
    || die "The dashboard files are incomplete in $SRC (missing: $MISSING_STATIC)." "update the checkout: cd $SRC && git pull"
  remove_root_pycache
  ok "program files found in $SRC"
  command -v python3 >/dev/null 2>&1 || die "python3 is missing." "sudo apt update && sudo apt install -y python3"

  os_id=$(. /etc/os-release 2>/dev/null && echo "${ID:-}" || true)
  os_ver=$(. /etc/os-release 2>/dev/null && echo "${VERSION_ID:-}" || true)
  os_name=$(. /etc/os-release 2>/dev/null && echo "${PRETTY_NAME:-unknown}" || echo unknown)
  if [ "$os_id" = "ubuntu" ] && { [ "$os_ver" = "24.04" ] || [ "$os_ver" = "22.04" ]; }; then ok "$os_name"
  else warn "$os_name - this wizard is tested on Ubuntu 24.04 / 22.04 LTS; continuing anyway"; fi

  for h in github.com pypi.org; do
    getent hosts "$h" >/dev/null 2>&1 \
      || die "No internet name lookup for $h (DNS)." \
        "check the network cable / Wi-Fi; test with: ping -c 3 1.1.1.1  and  resolvectl status"
  done
  for h in https://github.com https://pypi.org/; do
    https_ok "$h" || die "Cannot open $h (HTTPS)." \
      "check the internet connection and that the clock is right (date). Proxy/firewall at home? Try again in a minute."
  done
  ok "internet works (github.com, pypi.org)"

  avail_kb=$(df -Pk / | awk 'NR == 2 {print $4}' || true); avail_kb=${avail_kb:-0}
  if [ "$avail_kb" -lt 2097152 ]; then
    die "Only $((avail_kb / 1024)) MB free on the system disk - at least 2 GB is needed." \
      "free space: sudo apt clean ; sudo journalctl --vacuum-size=200M"
  elif [ "$avail_kb" -lt 5242880 ]; then warn "only $((avail_kb / 1048576)) GB free on the system disk (5+ GB recommended)"
  else ok "$((avail_kb / 1048576)) GB free on the system disk"; fi

  mem_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || true); mem_kb=${mem_kb:-0}
  if [ "$mem_kb" -lt 1500000 ]; then warn "only $((mem_kb / 1024)) MB memory - it should still work, slowly"
  else ok "$(( (mem_kb + 524288) / 1048576 )) GB memory"; fi

  ntp=$(timedatectl show -p NTP --value 2>/dev/null || true)
  if [ "$ntp" != "yes" ]; then
    if run_logged timedatectl set-ntp true; then ok "automatic clock synchronisation switched on"
    else warn "could not switch on automatic time sync" "sudo apt install -y systemd-timesyncd && sudo timedatectl set-ntp true"; fi
  fi
  synced=$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)
  if [ "$synced" = "yes" ]; then ok "clock is synchronised ($(date '+%Y-%m-%d %H:%M'))"
  else warn "clock not synchronised yet ($(date '+%Y-%m-%d %H:%M')) - usually fixes itself within minutes" \
    "if the date/time above is wrong: sudo timedatectl set-ntp true ; check later with: timedatectl"; fi
}

step_packages() {
  local f=/etc/apt/apt.conf.d/20auto-upgrades
  step "Installing system packages"
  say "  Installing: $PACKAGES"
  say "  This can take a few minutes. If Ubuntu is installing its own updates right now, the wizard waits for them."
  run_logged apt-get "${APT_OPTS[@]}" update \
    || { show_log_tail; die "Could not download the package lists (apt-get update)." \
      "check the internet connection; if it says 'Could not get lock', wait 10 minutes and run again"; }
  # shellcheck disable=SC2086
  run_logged env DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y $PACKAGES \
    || { show_log_tail; die "Installing the packages failed." \
      "run: sudo dpkg --configure -a  and then the wizard again"; }
  ok "packages installed"
  if ! grep -qs 'Unattended-Upgrade "1"' "$f"; then
    printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > "$f"
  fi
  if run_logged systemctl enable --now unattended-upgrades; then ok "automatic security updates are on"
  else warn "could not switch on automatic security updates" "sudo dpkg-reconfigure -plow unattended-upgrades"; fi
}

step_always_on() {
  local t all=1
  step "Keeping the computer always on"
  for t in $SLEEP_TARGETS; do
    [ "$(systemctl is-enabled "$t" 2>/dev/null || true)" = "masked" ] || all=0
  done
  if [ "$all" = 1 ]; then ok "sleep / suspend / hibernate were already disabled"
  # shellcheck disable=SC2086
  elif run_logged systemctl mask $SLEEP_TARGETS; then ok "sleep / suspend / hibernate disabled (the computer stays awake)"
  else warn "could not disable sleep mode" "sudo systemctl mask $SLEEP_TARGETS"; fi
  info "One-time BIOS setting so it switches itself back on after a power cut:"
  info "restart, press F1 at the Lenovo logo -> Power -> After Power Loss -> Power On -> F10 (save and exit)."
}

step_timezone() {
  local cur def
  step "Time zone"
  cur=$(timedatectl show -p Timezone --value 2>/dev/null || true)
  def=$(envget ELM_TIMEZONE 2>/dev/null || true); def=${def:-Europe/Sofia}
  say "  Used for 'what time of day' statistics. Current system time zone: ${cur:-unknown}"
  while :; do
    ask "Time zone (examples: Europe/Sofia, Europe/Berlin, UTC)" "$def"
    valid_timezone "$ANSWER" && break
    printf '    Unknown time zone "%s". Spelling matters (Europe/Sofia). List: timedatectl list-timezones\n' "$ANSWER" >&2
  done
  TZ_CHOSEN=$ANSWER
  if [ "$cur" = "$TZ_CHOSEN" ]; then ok "time zone: $TZ_CHOSEN"
  elif run_logged timedatectl set-timezone "$TZ_CHOSEN"; then ok "time zone set to $TZ_CHOSEN"
  else warn "could not change the system time zone (the tracker still uses $TZ_CHOSEN)" "sudo timedatectl set-timezone $TZ_CHOSEN"; fi
}

ask_site_url() {
  local def u
  def=$(site_url)
  say "  The address of Elmonium's section, starting with https:// - only up to the section name,"
  say "  for example https://www.site.example/section/ (anything after it, like screen/online, is cut off)."
  while :; do
    ask "Elmonium address" "$def"
    if u=$(normalize_site_url "$ANSWER"); then
      if placeholder_site_url "$u"; then
        printf '    That is only the example - please type the real Elmonium address.\n' >&2; continue
      fi
      break
    fi
    printf '    Please type the full address, starting with https:// (no spaces).\n' >&2
  done
  envset ELM_SITE_URL "$u"
  ok "Elmonium address: $u"
}

ask_site_credentials() {
  local cur_user
  cur_user=$(envget ELM_SITE_USERNAME)
  while :; do
    ask "Your Elmonium username (or the e-mail you log in with)" "$cur_user"
    [ -n "$ANSWER" ] && secret_storable "$ANSWER" && break
    printf '    Please type the username.\n' >&2
  done
  envset ELM_SITE_USERNAME "$ANSWER"
  if env_has_value ELM_SITE_PASSWORD; then
    ask_secret "Your Elmonium password (hidden while typing; Enter = keep the current one)" 1
  else
    ask_secret "Your Elmonium password (hidden while typing)"
  fi
  [ -z "$ANSWER" ] || envset ELM_SITE_PASSWORD "$ANSWER"
  ANSWER=""
}

ask_interval() {
  local def
  def=$(envget ELM_INTERVAL_MINUTES); valid_interval "$def" || def=60
  say "  How often to take a snapshot, in minutes. Allowed: $ALLOWED_INTERVALS"
  while :; do
    ask "Collection interval in minutes" "$def"
    valid_interval "$ANSWER" && break
    printf '    Please use one of: %s\n' "$ALLOWED_INTERVALS" >&2
  done
  envset ELM_INTERVAL_MINUTES "$ANSWER"
}

ask_admin_login() {
  local def has_pw
  def=$(envget ELM_ADMIN_USER); def=${def:-admin}
  has_pw=0; ! env_has_value ELM_ADMIN_PASSWORD_HASH || has_pw=1
  say "  The dashboard has a sign-in page. Choose the admin user and password for it."
  while :; do
    ask "Admin username" "$def"
    valid_admin_user "$ANSWER" && break
    printf '    Use 1-64 characters: letters a-z / A-Z, digits and . _ @ - (no spaces).\n' >&2
  done
  envset ELM_ADMIN_USER "$ANSWER"
  while :; do
    if [ "$has_pw" = 1 ]; then ask_secret "Admin password, at least 10 characters (Enter = keep the current one)" 1
    else ask_secret "Admin password, at least 10 characters (Enter = create a strong one for me)" 1; fi
    if [ -z "$ANSWER" ]; then
      if [ "$has_pw" = 1 ]; then return 0; fi
      GENERATED_PW=$(new_admin_password)
      set_admin_password "$GENERATED_PW"
      show_generated_pw
      return 0
    fi
    if valid_admin_password "$ANSWER"; then
      set_admin_password "$ANSWER"; ANSWER=""
      ok "admin password saved (only a secure hash of it is stored)"
      return 0
    fi
    printf '    Please use at least 10 characters (or press Enter to get a generated one).\n' >&2
  done
}

# 20 characters without look-alikes (no l/1/i/o/0), in groups of 4: about 99 bits, easy to type on a phone.
new_admin_password() {
  python3 -c 'import secrets
a = "abcdefghjkmnpqrstuvwxyz23456789"
p = "".join(secrets.choice(a) for _ in range(20))
print("-".join(p[i:i + 4] for i in range(0, 20, 4)))'
}

# Shown on screen only (not in the transcript), right away - so it is not lost if the wizard stops later.
show_generated_pw() {
  local a
  printf '\n' >&2
  box "Your dashboard admin password:  $GENERATED_PW" \
      "Save it now, best in a password manager (it is stored only as a hash)." \
      "Lost it later? Set a new one with: sudo elmctl admin-password" >&2
  log "  a generated admin password was shown on screen (not logged)"
  printf '  Press Enter when you have saved it: ' >&2
  IFS= read -r a || input_closed
  ok "admin password created (only a secure hash of it is stored)"
}

set_or_missing() { if env_has_value "$1"; then printf '(set)'; else printf '(MISSING)'; fi; }

show_current_settings() {
  local url; url=$(site_url)
  info "Elmonium address:   ${url:-(MISSING)}"
  info "Elmonium username:  $(envget ELM_SITE_USERNAME)"
  info "Elmonium password:  $(set_or_missing ELM_SITE_PASSWORD)"
  info "interval:           every $(envget ELM_INTERVAL_MINUTES) minutes"
  ! env_paused || info "collection:         PAUSED"
  info "admin user:         $(envget ELM_ADMIN_USER)"
  info "admin password:     $(set_or_missing ELM_ADMIN_PASSWORD_HASH)"
  [ -z "$(envget ELM_BACKUP_DIR)" ] || info "external backups:   $(envget ELM_BACKUP_DIR)"
}

step_settings() {
  local keep=0
  step "Your settings (Elmonium login, schedule, dashboard admin login)"
  mkdir -p "$APP"; chmod 750 "$APP"
  if [ ! -f "$ENV_FILE" ] && [ -f "$SRC/.env" ]; then
    ( umask 077; cp "$SRC/.env" "$ENV_FILE" ) && rm -f "$SRC/.env"
    ok "took the settings from $SRC/.env (and removed that copy)"
  fi
  if [ -f "$ENV_FILE" ]; then
    migrate_old_login
    say "  Existing settings found in $ENV_FILE:"
    show_current_settings
    if ask_yes_no "Keep these settings?" Y; then keep=1; fi
  else
    ( umask 077; cp "$SRC/.env.example" "$ENV_FILE" )
    chmod 600 "$ENV_FILE"
    envset ELM_PAUSED false
    say "  The tracker logs in to Elmonium with YOUR OWN account to read the 'online now' list."
    say "  The password is stored only on this computer, in $ENV_FILE (readable only by the service)."
  fi
  if [ "$keep" = 1 ]; then
    [ -n "$(site_url)" ] || ask_site_url
    if [ -z "$(envget ELM_SITE_USERNAME)" ] || [ -z "$(envget ELM_SITE_PASSWORD)" ]; then ask_site_credentials; fi
    valid_interval "$(envget ELM_INTERVAL_MINUTES)" || ask_interval
    if [ -z "$(envget ELM_ADMIN_USER)" ] || [ -z "$(envget ELM_ADMIN_PASSWORD_HASH)" ]; then ask_admin_login; fi
  else
    ask_site_url
    ask_site_credentials
    ask_interval
    ask_admin_login
  fi
  ensure_secret_key
  envset ELM_TIMEZONE "$TZ_CHOSEN"
  python3 "$ENVPY" has "$ENV_FILE" ELM_PAUSED || envset ELM_PAUSED false
  ok "settings saved in $ENV_FILE (private file, mode 600)"
}

# --update: never asks; converts an old plaintext dashboard login and reports what is still missing.
step_check_settings() {
  local k missing=""
  step "Checking your settings"
  migrate_old_login
  ensure_secret_key
  [ -n "$(site_url)" ] || missing=" ELM_SITE_URL"
  for k in ELM_SITE_USERNAME ELM_SITE_PASSWORD; do env_has_value "$k" || missing="$missing $k"; done
  if [ -n "$missing" ]; then
    warn "missing in $ENV_FILE:$missing - collection cannot run" "run the full wizard: cd $SRC && sudo bash deploy/setup.sh"
  else
    ok "Elmonium address and login are set"
  fi
  if env_has_value ELM_ADMIN_PASSWORD_HASH; then ok "admin sign-in is set up (user $(envget ELM_ADMIN_USER))"
  else warn "no admin password yet - the dashboard stays locked" "sudo elmctl admin-password"; fi
}

step_install() {
  step "Installing the program"
  say "  Copying to $APP, creating the Python environment and the background services (1-3 minutes)..."
  if ! run_logged bash "$SRC/deploy/install.sh" --src "$SRC" --skip-apt --from-setup; then
    show_log_tail 15
    die "Installing the program failed (see the lines above)." \
      "most often a network hiccup while downloading Python packages - simply run the wizard again"
  fi
  [ -x "$ELMCTL" ] || die "elmctl was not installed to $ELMCTL." "run the wizard again; details in $LOG_FILE"
  ok "installed in $APP"
  ok "services: elm-web (dashboard), elm-tracker.timer (collection), elm-backup.timer (daily backup 04:10)"
}

db_file() {
  local p; p=$(envget ELM_DB_PATH); p=${p:-data/elm.sqlite}
  case "$p" in /*) echo "$p" ;; *) echo "$APP/$p" ;; esac
}
last_run_id() { sqlite3 -readonly "$(db_file)" 'SELECT COALESCE(MAX(id), 0) FROM runs;' 2>/dev/null || echo 0; }
read_last_run() {
  local row
  row=$(sqlite3 -readonly -noheader -separator '|' "$(db_file)" \
    "SELECT id, status, n_online, substr(replace(coalesce(error, ''), char(10), ' '), 1, 200)
       FROM runs ORDER BY id DESC LIMIT 1;" 2>/dev/null || true)
  if [ -z "$row" ]; then RUN_ID=0; parse_run_row ""; return 0; fi
  RUN_ID=${row%%|*}
  parse_run_row "${row#*|}"
}

step_test_collection() {
  local tries=0 before
  step "Test: one snapshot from Elmonium"
  if env_paused; then
    warn "collection is paused, so no test was made" "sudo elmctl resume  then: sudo elmctl run"
    COLLECT_RESULT="paused"; return 0
  fi
  say "  This logs in to Elmonium ONCE with your account and reads the 'online now' list,"
  say "  exactly like the scheduled job does. It takes about 10-60 seconds."
  if ! ask_yes_no "Run the test now?" Y; then
    info "Skipped. Test later with: sudo elmctl run"; return 0
  fi
  while :; do
    before=$(last_run_id)
    say "  Collecting..."
    run_logged "$ELMCTL" run || true
    read_last_run
    if [ "${RUN_ID:-0}" -le "${before:-0}" ] 2>/dev/null; then
      show_log_tail 10
      fail "the test did not record a result" "look at the lines above; try by hand: sudo elmctl run"
      COLLECT_RESULT="no result"; return 0
    fi
    case "$RUN_STATUS" in
      ok)
        ok "logged in and saw $RUN_N people online right now"
        COLLECT_RESULT="ok ($RUN_N online)"; return 0 ;;
      login_failed)
        fail "Elmonium did not accept the username / password"
        if [ "$tries" -lt 2 ] && ask_yes_no "Type the Elmonium username and password again?" Y; then
          tries=$((tries + 1)); ask_site_credentials; continue
        fi
        info "After 3 failed logins in a row the tracker waits 6 hours before trying again (protects your account)."
        info "Check the login on the Elmonium website in a browser, then run this wizard again (answer 'n' to keep settings)."
        COLLECT_RESULT="login failed"; return 0 ;;
      login_backoff)
        fail "not tried: several logins failed recently, so the tracker waits 6 hours (protects your account)" \
          "check the login on the Elmonium website in a browser; fix it with this wizard; after 6 hours: sudo elmctl run"
        COLLECT_RESULT="waiting after failed logins"; return 0 ;;
      *)
        fail "the snapshot failed: ${RUN_ERR:-unknown error}" \
          "details: tail -n 40 $LOG_FILE ; later runs: journalctl -u elm-tracker -n 50 --no-pager ; retry: sudo elmctl run"
        COLLECT_RESULT="error"; return 0 ;;
    esac
  done
}

http_code() {   # http_code URL -> HTTP status code (000 = no answer)
  curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$1" 2>/dev/null || true
}

login_code() {   # login_code port user password -> HTTP status of POST /api/login (password only on stdin)
  printf '%s\n%s' "$2" "$3" | login_json | curl -s -o /dev/null -w '%{http_code}' --max-time 10 \
    -H 'Content-Type: application/json' -H 'X-Requested-With: elmonium' --data-binary @- \
    "http://127.0.0.1:$1/api/login" 2>/dev/null || true
}

# The dashboard needs a few seconds to start after a restart; wait up to 30 s for /healthz (silently).
wait_for_dashboard() {
  local port i
  port=$(envget ELM_WEB_PORT); port=${port:-8080}
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    [ "$(http_code "http://127.0.0.1:$port/healthz")" != "200" ] || return 0
    sleep 2
  done
  return 0
}

step_dashboard() {
  local port user code i
  step "Dashboard check"
  port=$(envget ELM_WEB_PORT); port=${port:-8080}; WEB_PORT=$port
  user=$(envget ELM_ADMIN_USER); user=${user:-admin}
  code=""
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    code=$(http_code "http://127.0.0.1:$port/healthz")
    [ "$code" != "200" ] || break
    sleep 2
  done
  if [ "$code" != "200" ]; then
    fail "the dashboard does not answer on port $port (code ${code:-none})" \
      "journalctl -u elm-web -n 50 --no-pager ; sudo systemctl restart elm-web"
    return 0
  fi
  ok "the dashboard answers on port $port"
  if [ -n "$ADMIN_PW" ]; then
    code=$(login_code "$port" "$user" "$ADMIN_PW")
    case "$code" in
      200) ok "signing in as $user works" ;;
      401) fail "the dashboard rejected the admin password" "sudo elmctl admin-password ; then sign in again" ;;
      429) warn "too many sign-in attempts right now - the login test was skipped" "wait 15 minutes, then sign in in the browser" ;;
      503) fail "the dashboard says its admin login is not configured" "sudo elmctl admin-password" ;;
      *) fail "the sign-in test failed (code ${code:-none})" "journalctl -u elm-web -n 50 --no-pager ; sudo systemctl restart elm-web" ;;
    esac
  else
    code=$(http_code "http://127.0.0.1:$port/api/me")
    case "$code" in
      401) ok "the sign-in page is active (user $user, your existing password)" ;;
      503) fail "the dashboard says its admin login is not configured" "sudo elmctl admin-password" ;;
      *) warn "unexpected answer from the dashboard (code ${code:-none})" "journalctl -u elm-web -n 50 --no-pager" ;;
    esac
  fi
}

read_tailscale() {
  TS_IP=$(tailscale ip -4 2>/dev/null | head -1 || true)
  TS_NAME=""
  [ -n "$TS_IP" ] || return 1
  TS_NAME=$(tailscale status --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
name = ((d.get("Self") or {}).get("DNSName") or "").rstrip(".")
if name and (d.get("CurrentTailnet") or {}).get("MagicDNSEnabled", True):
    print(name.split(".")[0])
' 2>/dev/null || true)
  return 0
}

step_tailscale() {
  local port=${WEB_PORT:-8080}
  step "Remote access from anywhere with Tailscale (optional)"
  if command -v tailscale >/dev/null 2>&1 && read_tailscale; then
    ok "Tailscale is already connected: http://$TS_IP:$port"
    [ -z "$TS_NAME" ] || ok "also by name: http://$TS_NAME:$port"
    return 0
  fi
  say "  Tailscale is a free private network: open the dashboard from your laptop or phone anywhere,"
  say "  without opening your home router. You need a free Tailscale account and the Tailscale app"
  say "  on the laptop / phone (sign in there with the same account)."
  if ! ask_yes_no "Set up Tailscale now?" Y; then info "Skipped. You can do it later by running this wizard again."; return 0; fi
  if ! command -v tailscale >/dev/null 2>&1; then
    say "  Installing Tailscale with the official installer from tailscale.com ..."
    if ! run_logged sh -c 'curl -fsSL https://tailscale.com/install.sh | sh'; then
      show_log_tail 8
      fail "installing Tailscale failed" "try later by hand: curl -fsSL https://tailscale.com/install.sh | sh"
      return 0
    fi
    ok "Tailscale installed"
  fi
  run_logged systemctl enable --now tailscaled || true
  say ""
  say "  Tailscale now prints a login link (https://login.tailscale.com/...)."
  say "  Open that link in the browser on your laptop or phone, sign in and approve this computer."
  say "  The wizard continues by itself once you have approved it (it waits up to 10 minutes)."
  say ""
  if tailscale up --timeout=10m 2>&1 | tee -a "${LOG_FILE:-/dev/null}"; then :; fi
  if read_tailscale; then
    ok "Tailscale connected: http://$TS_IP:$port"
    [ -z "$TS_NAME" ] || ok "also by name: http://$TS_NAME:$port"
  else
    warn "Tailscale is not connected yet" "run: sudo tailscale up   and open the link it prints"
  fi
}

step_firewall() {
  local port=${WEB_PORT:-8080} s subnets p extra
  step "Firewall"
  say "  Blocks everything coming in except: SSH (so you can always log in) and the dashboard"
  say "  from your home network and from Tailscale."
  if ! ask_yes_no "Turn on the firewall?" Y; then warn "firewall left as it is" "run the wizard again to turn it on"; return 0; fi
  command -v ufw >/dev/null 2>&1 || { fail "ufw is not installed" "sudo apt install -y ufw ; then run the wizard again"; return 0; }
  # SSH first - never lock the owner out.
  if ufw app info OpenSSH >/dev/null 2>&1; then
    run_logged ufw allow OpenSSH || { fail "could not allow SSH - firewall NOT turned on" "sudo ufw allow OpenSSH"; return 0; }
  else
    run_logged ufw allow 22/tcp || { fail "could not allow SSH - firewall NOT turned on" "sudo ufw allow 22/tcp"; return 0; }
  fi
  extra=$(sshd -T 2>/dev/null | awk '$1 == "port" && $2 != "22" {print $2}' || true)
  for p in $extra; do
    run_logged ufw allow "$p/tcp" || { fail "could not allow SSH port $p - firewall NOT turned on" "sudo ufw allow $p/tcp"; return 0; }
  done
  ok "SSH allowed${extra:+ (also port(s) $extra)}"
  subnets=$(lan_subnets)
  for s in $subnets; do
    if run_logged ufw allow from "$s" to any port "$port" proto tcp comment 'elm dashboard (home network)'; then
      ok "dashboard allowed from the home network $s"
    else warn "could not add the rule for $s" "sudo ufw allow from $s to any port $port proto tcp"; fi
  done
  [ -n "$subnets" ] || warn "no home network found - the dashboard will only be reachable through Tailscale" \
    "when connected to the router: sudo ufw allow from 192.168.1.0/24 to any port $port proto tcp"
  run_logged ufw allow in on tailscale0 to any port "$port" proto tcp comment 'elm dashboard (Tailscale)' \
    && ok "dashboard allowed through Tailscale" || warn "could not add the Tailscale rule"
  if command -v tailscale >/dev/null 2>&1; then run_logged ufw allow 41641/udp comment 'tailscale direct' || true; fi
  run_logged ufw default deny incoming || true
  run_logged ufw default allow outgoing || true
  if run_logged ufw --force enable; then ok "firewall is on"
  else fail "could not turn on the firewall" "sudo ufw --force enable ; sudo ufw status verbose"; fi
}

mount_with_type() {   # mount_with_type uuid type -> 0 if mounted at $BACKUP_MNT through the fstab entry
  local uuid=$1 type=$2 tmp
  tmp="$TMPD/fstab.new"
  fstab_without_ours "$FSTAB" > "$tmp"
  { printf '%s\n' "$FSTAB_MARK"; fstab_line "$uuid" "$type" "$(id -u elm)" "$(id -g elm)"; } >> "$tmp"
  cat "$tmp" > "$FSTAB"
  run_logged systemctl daemon-reload || true
  run_logged mount -a || true
  mountpoint -q "$BACKUP_MNT"
}

setup_backup_disk() {   # dev fstype uuid current_mountpoint
  local dev=$1 fs=$2 uuid=$3 cur=$4 types t mounted=0 dir="$BACKUP_MNT/elm-backups"
  case "$fs" in
    ext4) types="ext4" ;;
    exfat) types="exfat" ;;
    # ntfs-3g first: after a power cut it still mounts the (then "dirty") disk; ntfs3 refuses until it is repaired.
    ntfs|ntfs3) types="ntfs-3g ntfs3" ;;
    *) fail "file system $fs is not supported"; return 0 ;;
  esac
  if [ -n "$cur" ] && [ "$cur" != "$BACKUP_MNT" ]; then
    say "  The disk is currently opened at $cur - closing it there so it can be mounted at $BACKUP_MNT."
    run_logged umount "$dev" || { fail "the disk is in use and could not be closed" \
      "close any file windows / programs using it (or unplug and re-plug it), then run the wizard again"; return 0; }
  fi
  if mountpoint -q "$BACKUP_MNT" && [ "$cur" != "$BACKUP_MNT" ]; then
    fail "something else is already mounted at $BACKUP_MNT" "sudo umount $BACKUP_MNT ; then run the wizard again"; return 0
  fi
  install -d -m 755 "$BACKUP_MNT"
  [ -f "$FSTAB.elm-setup.bak" ] || cp -p "$FSTAB" "$FSTAB.elm-setup.bak"
  [ "$cur" != "$BACKUP_MNT" ] || run_logged umount "$BACKUP_MNT" || true
  for t in $types; do
    if [ "$t" = "ntfs-3g" ] && ! command -v ntfs-3g >/dev/null 2>&1; then
      say "  Installing the NTFS helper (ntfs-3g)..."
      run_logged env DEBIAN_FRONTEND=noninteractive apt-get "${APT_OPTS[@]}" install -y ntfs-3g || continue
    fi
    if mount_with_type "$uuid" "$t"; then mounted=1; break; fi
    log "mounting as $t failed"
  done
  if [ "$mounted" != 1 ]; then
    fstab_without_ours "$FSTAB" > "$TMPD/fstab.restore" && cat "$TMPD/fstab.restore" > "$FSTAB"
    run_logged systemctl daemon-reload || true
    show_log_tail 6
    if [ "$fs" = "ntfs" ] || [ "$fs" = "ntfs3" ]; then
      fail "the NTFS disk could not be mounted (your files were not touched)" \
        "it was probably not closed cleanly by Windows: on a Windows PC run 'chkdsk X: /f', use 'Safely remove', turn off Fast Startup, then run the wizard again"
    else
      fail "the disk could not be mounted (your files were not touched)" "sudo dmesg | tail -n 20 ; then run the wizard again"
    fi
    return 0
  fi
  ok "disk mounted at $BACKUP_MNT ($t), also automatically after a restart (if plugged in)"
  install -d "$dir" 2>/dev/null || mkdir -p "$dir"
  if [ "$fs" = "ext4" ]; then chown elm:elm "$dir"; chmod 700 "$dir"; fi
  if sudo -u elm sh -c 'f="$1/.elm-write-test"; echo test > "$f" && rm -f "$f"' sh "$dir"; then
    ok "the tracker can write to $dir ($(df -h "$BACKUP_MNT" | awk 'NR == 2 {print $4}' || true) free)"
  else
    fail "the tracker cannot write to $dir" "sudo elmctl doctor ; run the wizard again"; return 0
  fi
  envset ELM_BACKUP_DIR "$dir"
  if [ -f "$(db_file)" ]; then
    if run_logged systemctl start elm-backup.service; then ok "first backup made (local + external disk)"
    else warn "the first backup failed" "journalctl -u elm-backup -n 20 --no-pager"; fi
  fi
}

step_backup_disk() {
  local cur sys pick line dev fs uuid size label mnt tran usable note
  local -a good=()
  step "Backups to an external USB disk (optional)"
  cur=$(envget ELM_BACKUP_DIR)
  if [ -n "$cur" ]; then
    if mountpoint -q "$BACKUP_MNT"; then ok "already set up: $cur"; else warn "set up ($cur), but the disk is not plugged in / mounted"; fi
    ask_yes_no "Change the backup disk?" N || return 0
  else
    say "  Every night a copy of the database also goes to the external disk (newest 60 days are kept)."
    say "  Your files on that disk are not touched: the wizard NEVER formats or erases anything,"
    say "  it only adds a folder 'elm-backups'. Supported: NTFS, exFAT, ext4."
    ask_yes_no "Set up backups to an external disk now? (skip if the disk isn't plugged in)" N || return 0
  fi
  sys=$(system_disks)
  [ -n "$(trim "$sys")" ] || { fail "could not tell which disk Ubuntu runs from - skipped for safety"; return 0; }
  say "  Disks found (the system disk $(trim "$sys") is never offered):"
  while IFS= read -r line; do
    IFS=$'\037' read -r dev fs uuid size label mnt tran usable note <<< "$line"
    if [ "$usable" = 1 ]; then
      good+=("$line")
      info "${#good[@]}) $dev  $size  $fs  ${label:-(no name)}  [$tran]${mnt:+  open at $mnt}"
    else
      info "-) $dev  $size  ${fs:-?}  ${label:-}  - not usable: $note"
    fi
  done < <(lsblk -P -p -o NAME,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT,TRAN,UUID,PKNAME 2>/dev/null \
    | parse_lsblk_candidates "$sys" || true)
  if [ "${#good[@]}" -eq 0 ]; then
    warn "no usable external disk found" "plug the disk in, wait 10 seconds, then run the wizard again (keep your settings)"
    return 0
  fi
  while :; do
    ask "Number of the disk to use (Enter = skip)" ""
    pick=$ANSWER
    [ -n "$pick" ] || { info "Skipped."; return 0; }
    if [[ $pick =~ ^[0-9]+$ ]] && [ "$pick" -ge 1 ] && [ "$pick" -le "${#good[@]}" ]; then break; fi
    printf '    Please type one of the numbers shown above.\n' >&2
  done
  IFS=$'\037' read -r dev fs uuid size label mnt tran usable note <<< "${good[$((pick - 1))]}"
  case " $sys " in *" $dev "*) fail "that is the system disk - refused"; return 0 ;; esac
  ask_yes_no "Use $dev ($size, ${label:-no name}) for backups? Nothing on it will be deleted." Y || return 0
  setup_backup_disk "$dev" "$fs" "$uuid" "$mnt"
}

final_summary() {
  local port user interval paused=0 line s
  local -a ips=()
  port=$(envget ELM_WEB_PORT); port=${port:-8080}
  user=$(envget ELM_ADMIN_USER); user=${user:-admin}; interval=$(envget ELM_INTERVAL_MINUTES)
  ! env_paused || paused=1
  while IFS= read -r line; do [ -z "$line" ] || ips+=("$line"); done < <(lan_ips)
  command -v tailscale >/dev/null 2>&1 && read_tailscale || true
  SHOW_PW=0 summary_lines "$port" "$user" "${interval:-60}" "$paused" "${ips[@]+"${ips[@]}"}"
  for s in "${SUMMARY[@]}"; do log "  | $s"; done     # transcript copy, without the password
  SHOW_PW=1 summary_lines "$port" "$user" "${interval:-60}" "$paused" "${ips[@]+"${ips[@]}"}"
  printf '\n'
  box "${SUMMARY[@]}"
  GENERATED_PW=""; ADMIN_PW=""
}

step_done() {
  local rc=0
  step "Final check"
  wait_for_dashboard
  if [ -x "$ELMCTL" ]; then
    "$ELMCTL" doctor 2>&1 | tee -a "${LOG_FILE:-/dev/null}" || rc=$?
  else
    rc=1; fail "elmctl is not installed" "run the wizard again"
  fi
  [ "$MODE" = "update" ] || [ "$rc" -eq 0 ] || info "Some checks above need attention - each has a 'How to fix' line."
  if [ "$MODE" = "update" ]; then
    printf '\n'
    if [ "$rc" -eq 0 ]; then say "Update finished. Settings and data were kept."
    else say "Update finished, but 'elmctl doctor' reported problems (see above)."; fi
    return 0
  fi
  final_summary
  printf '\n'
  if ask_yes_no "Restart the computer now to test that everything comes back by itself?" N; then
    say "Restarting. Wait 1-2 minutes, connect again (ssh $SUDO_USER@$(lan_ips | head -1 || true)) and run:  sudo elmctl doctor"
    log "reboot requested"
    sleep 3
    systemctl reboot
  else
    info "Later, after any restart, check with:  sudo elmctl doctor"
  fi
}

usage() { sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

main() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --update) MODE=update ;;
      -h|--help) usage; return 0 ;;
      *) printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; return 2 ;;
    esac
    shift
  done
  trap on_int INT TERM
  trap 'on_err $LINENO "$BASH_COMMAND"' ERR
  trap cleanup EXIT
  need_root
  TMPD=$(mktemp -d)
  init_log
  printf '%sElmonium - setup wizard%s (%s)\n' "$C_B" "$C_0" "$( [ "$MODE" = update ] && echo update || echo install )"
  printf 'Press Enter to accept the [default] answer. Ctrl-C stops at any time; running it again is safe.\n'
  if [ "$MODE" = "update" ]; then
    [ -f "$ENV_FILE" ] || die "Nothing is installed yet ($ENV_FILE is missing)." "run the full wizard: cd $SRC && sudo bash deploy/setup.sh"
    TOTAL=5
    step_preflight
    step_packages
    step_check_settings
    step_install
    step_done
    return 0
  fi
  TOTAL=12
  step_preflight
  step_packages
  step_always_on
  step_timezone
  step_settings
  step_install
  step_test_collection
  step_dashboard
  step_tailscale
  step_firewall
  step_backup_disk
  step_done
}

# Tests source this file with ELM_SETUP_SOURCE_ONLY=1 to get the functions without running anything.
if [ "${ELM_SETUP_SOURCE_ONLY:-0}" = "1" ]; then return 0 2>/dev/null || exit 0; fi
main "$@"
