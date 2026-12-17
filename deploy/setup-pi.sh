#!/usr/bin/env bash
# Sets up a Raspberry Pi OS (64-bit) system to run bird-cards, plus
# BirdNET-Go in Docker unless --skip-birdnet is given.
#
# Run on the Pi, from a copy of this project, as your login user via sudo:
#   sudo bash deploy/setup-pi.sh [--skip-birdnet]
# (deploy/push-to-pi.sh does the copy and runs this for you.)
#
# Safe to re-run: existing site config, secrets, cache, output and the
# BirdNET-Go setup are kept; the bird-cards code is updated in place.
set -Eeuo pipefail

SITE_TZ="${SITE_TZ:-America/Winnipeg}"
# 0.0.0.0 = BirdNET-Go web UI reachable from the LAN; 127.0.0.1 = Pi only.
BIRDNET_BIND_ADDR="${BIRDNET_BIND_ADDR:-0.0.0.0}"
APP_DIR=/opt/bird-cards
ETC_DIR=/etc/bird-cards
DATA_DIR=/srv/bird-cards
INSTALL_BIRDNET=1

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
step() { printf '\n==> %s\n' "$*"; }

for arg in "$@"; do
  case "$arg" in
    --skip-birdnet) INSTALL_BIRDNET=0 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) die "unknown option: $arg" ;;
  esac
done

[[ $EUID -eq 0 ]] || die "run with sudo: sudo bash $0"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[[ -f "$SRC/pyproject.toml" && -d "$SRC/src/bird_cards" ]] \
  || die "run this from a copy of the bird-cards project"
ADMIN="${SUDO_USER:-}"
if (( INSTALL_BIRDNET )) && [[ -z "$ADMIN" || "$ADMIN" == root ]]; then
  die "run via sudo from your normal login user (BirdNET-Go is set up in that user's home), or pass --skip-birdnet"
fi

step "Setting timezone to $SITE_TZ"
timedatectl set-timezone "$SITE_TZ"

step "Installing system packages"
pkgs=(python3-venv python3-pip)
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
if [[ ! -f "$ETC_DIR/site.toml" ]]; then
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

step "Installing the nightly timer"
install -m 0644 "$SRC/deploy/bird-cards.service" "$SRC/deploy/bird-cards.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now bird-cards.timer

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
      BIRDNET_BIND_ADDR="$BIRDNET_BIND_ADDR" \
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
BirdNET-Go: $BIRDNET_STATUS

Next steps:
EOF
n=1
if (( NEEDS_CONFIG )); then
  echo "  $((n++)). Edit the site settings (name, display_address, detector):"
  echo "       sudo nano $ETC_DIR/site.toml"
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
echo "  $((n++)). Share $DATA_DIR/output on the network for the photo frame (not done by this script)."
