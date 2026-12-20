#!/usr/bin/env bash
# Sets up a Raspberry Pi OS (64-bit) system to run bird-cards, plus
# BirdNET-Go in Docker unless --skip-birdnet is given.
#
# Run on the Pi, from a copy of this project, as your login user via sudo:
#   sudo bash deploy/setup-pi.sh [--config FILE] [--skip-birdnet]
# (deploy/push-to-pi.sh does the copy and runs this for you.)
#
# --config FILE installs FILE as the site config, with its [paths] pointed at
# /srv/bird-cards. The system and BirdNET-Go timezone come from the site config.
# Safe to re-run: secrets, cache, output and the BirdNET-Go setup are kept, as
# is the site config unless --config is given; the code is updated in place.
set -Eeuo pipefail

# 0.0.0.0 = BirdNET-Go web UI reachable from the LAN; 127.0.0.1 = Pi only.
BIRDNET_BIND_ADDR="${BIRDNET_BIND_ADDR:-0.0.0.0}"
APP_DIR=/opt/bird-cards
ETC_DIR=/etc/bird-cards
DATA_DIR=/srv/bird-cards
SHARE_NAME=bird-cards   # read-only SMB share of $DATA_DIR/output for the photo frame
SHARE_USER=birdframe    # the only account allowed to read it
INSTALL_BIRDNET=1
CONFIG_SRC=""

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
step() { printf '\n==> %s\n' "$*"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-birdnet) INSTALL_BIRDNET=0 ;;
    --config) [[ $# -ge 2 ]] || die "--config needs a file"; CONFIG_SRC="$2"; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
  shift
done
[[ -z "$CONFIG_SRC" || -f "$CONFIG_SRC" ]] || die "config file not found: $CONFIG_SRC"

[[ $EUID -eq 0 ]] || die "run with sudo: sudo bash $0"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -f "$SRC/pyproject.toml" && -d "$SRC/src/bird_cards" ]] \
  || die "run this from a copy of the bird-cards project"
ADMIN="${SUDO_USER:-}"
if (( INSTALL_BIRDNET )) && [[ -z "$ADMIN" || "$ADMIN" == root ]]; then
  die "run via sudo from your normal login user (BirdNET-Go is set up in that user's home), or pass --skip-birdnet"
fi

step "Installing system packages"
pkgs=(python3-venv python3-pip samba)
if (( INSTALL_BIRDNET )); then
  pkgs+=(curl alsa-utils)
  command -v docker >/dev/null || pkgs+=(docker.io docker-compose)
fi
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y "${pkgs[@]}"

step "Turning off Wi-Fi power saving"
# Power saving makes the Pi drop off the network / stop answering at random.
install -d /etc/NetworkManager/conf.d
printf '[connection]\nwifi.powersave = 2\n' > /etc/NetworkManager/conf.d/wifi-powersave-off.conf
if command -v iw >/dev/null && ip link show wlan0 >/dev/null 2>&1; then
  iw dev wlan0 set power_save off || true   # take effect now; the file covers reboots
fi

step "Installing bird-cards into $APP_DIR"
id birdcards >/dev/null 2>&1 \
  || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin birdcards
install -d -o birdcards -g birdcards "$APP_DIR" "$DATA_DIR" "$DATA_DIR/output" "$DATA_DIR/cache"
install -d -m 0755 "$ETC_DIR"
if [[ "$SRC" != "$APP_DIR" ]]; then
  rm -rf "$APP_DIR/src" "$APP_DIR/deploy" "$APP_DIR/build"
  cp -r "$SRC/src" "$SRC/deploy" "$SRC/pyproject.toml" "$SRC/config.example.toml" "$APP_DIR/"
fi
find "$APP_DIR/src" -name '*.egg-info' -prune -exec rm -rf {} +
chown -R birdcards:birdcards "$APP_DIR"
as_app() { runuser -u birdcards -- env HOME="$APP_DIR" "$@"; }
[[ -x "$APP_DIR/.venv/bin/python" ]] || as_app python3 -m venv "$APP_DIR/.venv"
as_app "$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
as_app "$APP_DIR/.venv/bin/pip" install --quiet "$APP_DIR"
# Same version number on every deploy, so force the code itself to update.
as_app "$APP_DIR/.venv/bin/pip" install --quiet --force-reinstall --no-deps "$APP_DIR"

step "Configuring $ETC_DIR"
NEEDS_CONFIG=0
if [[ -n "$CONFIG_SRC" ]]; then
  # The given settings, but with this Pi's output and cache folders.
  tmp="$(mktemp)"
  python3 - "$CONFIG_SRC" "$DATA_DIR" > "$tmp" <<'PY'
import re, sys
path, data_dir = sys.argv[1], sys.argv[2]
text = open(path, encoding="utf-8").read()
for key, folder in (("output_dir", "output"), ("cache_dir", "cache")):
    text, count = re.subn(rf'(?m)^(\s*{key}\s*=\s*).*$',
                          lambda m: f'{m.group(1)}"{data_dir}/{folder}"', text)
    if count != 1:
        sys.exit(f"{path}: expected exactly one {key} setting")
sys.stdout.write(text)
PY
  install -m 0644 "$tmp" "$ETC_DIR/site.toml"
  rm -f "$tmp"
  echo "Installed $ETC_DIR/site.toml from $CONFIG_SRC."
elif [[ ! -f "$ETC_DIR/site.toml" ]]; then
  install -m 0644 "$SRC/config.example.toml" "$ETC_DIR/site.toml"
  NEEDS_CONFIG=1
  echo "Created $ETC_DIR/site.toml from the example."
else
  echo "Keeping existing $ETC_DIR/site.toml."
fi
if [[ ! -f "$ETC_DIR/secrets.env" ]]; then
  install -m 0600 -o root -g root /dev/null "$ETC_DIR/secrets.env"
  if [[ -t 0 ]]; then
    read -rsp "Gemini API key (input hidden; press Enter to add it later): " key; echo
    [[ -n "$key" ]] && printf 'GEMINI_API_KEY=%s\n' "$key" >> "$ETC_DIR/secrets.env"
    unset key
  fi
else
  echo "Keeping existing $ETC_DIR/secrets.env."
fi
grep -q '^GEMINI_API_KEY=.' "$ETC_DIR/secrets.env" && HAS_KEY=1 || HAS_KEY=0

# Loading the config also validates it. The site's timezone is set only there.
SITE_TZ="$(as_app "$APP_DIR/.venv/bin/python" -c \
  'import sys; from pathlib import Path; from bird_cards.config import load_config; print(load_config(Path(sys.argv[1])).timezone.key)' \
  "$ETC_DIR/site.toml")" || die "$ETC_DIR/site.toml is not a valid config"
step "Setting timezone to $SITE_TZ (from $ETC_DIR/site.toml)"
timedatectl set-timezone "$SITE_TZ"

step "Installing the nightly timer"
install -m 0644 "$SRC/deploy/bird-cards.service" "$SRC/deploy/bird-cards.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now bird-cards.timer

step "Sharing $DATA_DIR/output as \\\\$(hostname)\\$SHARE_NAME (read-only)"
id "$SHARE_USER" >/dev/null 2>&1 \
  || useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$SHARE_USER"
cat > /etc/samba/bird-cards.conf <<SMB
# Written by bird-cards deploy/setup-pi.sh; re-running it overwrites this file.
[$SHARE_NAME]
   comment = Backyard bird cards
   path = $DATA_DIR/output
   read only = yes
   browseable = yes
   guest ok = no
   valid users = $SHARE_USER
   # Hide the job's .bird-cards-* staging folder from the frame.
   veto files = /.*/
SMB
grep -qxF 'include = /etc/samba/bird-cards.conf' /etc/samba/smb.conf \
  || printf '\ninclude = /etc/samba/bird-cards.conf\n' >> /etc/samba/smb.conf
testparm -s >/dev/null 2>&1 || die "Samba config is invalid; run: testparm -s"
if ! pdbedit -L 2>/dev/null | grep -q "^$SHARE_USER:" && [[ -t 0 ]]; then
  while :; do
    read -rsp "Password the photo frame will use for user $SHARE_USER (Enter to set later): " pw1; echo
    [[ -z "$pw1" ]] && break
    read -rsp "Same password again: " pw2; echo
    if [[ "$pw1" == "$pw2" ]]; then
      printf '%s\n%s\n' "$pw1" "$pw1" | smbpasswd -s -a "$SHARE_USER" >/dev/null
      break
    fi
    echo "Passwords differ; try again."
  done
  unset pw1 pw2
fi
pdbedit -L 2>/dev/null | grep -q "^$SHARE_USER:" && HAS_SHARE_PW=1 || HAS_SHARE_PW=0
systemctl enable smbd >/dev/null 2>&1
systemctl restart smbd

BIRDNET_STATUS="skipped (--skip-birdnet)"
if (( INSTALL_BIRDNET )); then
  step "Setting up BirdNET-Go for user $ADMIN"
  systemctl enable --now docker
  docker compose version >/dev/null 2>&1 \
    || die "'docker compose' is not available; install the Docker Compose plugin and re-run"
  usermod -aG docker,audio "$ADMIN"
  if arecord -l 2>/dev/null | grep -q '^card'; then
    # runuser picks up the new group memberships; no re-login needed.
    runuser -u "$ADMIN" -- env HOME="$(getent passwd "$ADMIN" | cut -d: -f6)" \
      BIRDNET_BIND_ADDR="$BIRDNET_BIND_ADDR" BIRDNET_TZ="$SITE_TZ" \
      bash "$SRC/launch-local-birdnet.sh"
    if [[ "$BIRDNET_BIND_ADDR" == 127.0.0.1 ]]; then
      BIRDNET_STATUS="running (web UI on the Pi only, at http://127.0.0.1:8080)"
    else
      BIRDNET_STATUS="running (web UI at http://$(hostname).local:8080)"
    fi
  else
    BIRDNET_STATUS="NOT started: no microphone found. Plug in a USB mic and re-run this script."
  fi
fi

step "Done"
cat <<EOF
bird-cards: installed; timer runs nightly at 00:05 ($SITE_TZ).
Site config: $ETC_DIR/site.toml
BirdNET-Go: $BIRDNET_STATUS
Photo frame share: smb://$(hostname).local/$SHARE_NAME (user $SHARE_USER, read-only)

Next steps:
EOF
n=1
if (( NEEDS_CONFIG )); then
  echo "  $((n++)). It holds example settings. Put the site's in config.toml on your"
  echo "       computer and re-run deploy/push-to-pi.sh (or: sudo nano $ETC_DIR/site.toml)."
fi
if (( ! HAS_KEY )); then
  echo "  $((n++)). Add GEMINI_API_KEY=... (and BIRDNET_GO_PASSWORD=... if needed):"
  echo "       sudo nano $ETC_DIR/secrets.env"
fi
if (( INSTALL_BIRDNET )); then
  if [[ "$BIRDNET_BIND_ADDR" == 127.0.0.1 ]]; then
    echo "  $((n++)). Pick the microphone in BirdNET-Go. Its UI only listens on the Pi, so"
    echo "       from your computer run:  ssh -L 8080:127.0.0.1:8080 $ADMIN@$(hostname).local"
    echo "       then open http://127.0.0.1:8080"
  else
    echo "  $((n++)). Open http://$(hostname).local:8080 (or http://<pi-ip>:8080), pick the"
    echo "       microphone, and turn on BirdNET-Go's login/security settings: anyone on"
    echo "       your network can otherwise change its settings."
  fi
fi
echo "  $((n++)). Test a run now:"
echo "       sudo systemctl start bird-cards.service"
echo "       sudo journalctl -u bird-cards.service -n 50 --no-pager"
if (( ! HAS_SHARE_PW )); then
  echo "  $((n++)). Set the photo frame's share password:"
  echo "       sudo smbpasswd -a $SHARE_USER"
fi
echo "  $((n++)). In Fotoo, add a local network (SMB) source: server $(hostname).local"
echo "       (or the Pi's IP), share $SHARE_NAME, user $SHARE_USER and its password."
