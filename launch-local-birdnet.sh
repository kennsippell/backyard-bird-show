#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="$HOME/birdnet-go-app"
COMPOSE_URL="https://raw.githubusercontent.com/tphakala/birdnet-go/main/Docker/docker-compose.yml"
# Address the web UI listens on: 127.0.0.1 = this machine only,
# 0.0.0.0 = reachable from the local network.
BIND_ADDR="${BIRDNET_BIND_ADDR:-127.0.0.1}"
# BirdNET-Go's timezone: BIRDNET_TZ (setup-pi.sh passes the site config's), else this machine's.
BIRDNET_TZ="${BIRDNET_TZ:-$(timedatectl show -p Timezone --value 2>/dev/null || true)}"
[[ -n "$BIRDNET_TZ" ]] || BIRDNET_TZ="$(readlink /etc/localtime 2>/dev/null | sed 's#.*/zoneinfo/##')"
[[ -n "$BIRDNET_TZ" ]] || { echo "Could not tell this machine's timezone; set BIRDNET_TZ" >&2; exit 1; }
[[ "$BIND_ADDR" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || { echo "BIRDNET_BIND_ADDR must be an IPv4 address" >&2; exit 1; }

command -v docker >/dev/null || { echo "Docker is required" >&2; exit 1; }
command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }
docker info >/dev/null
test -d /dev/snd || { echo "/dev/snd not found; microphone device is unavailable" >&2; exit 1; }
AUDIO_GID="$(getent group audio | cut -d: -f3 || true)"
test -n "$AUDIO_GID" || { echo "Host audio group not found" >&2; exit 1; }

mkdir -p "$APP_DIR/config" "$APP_DIR/data/clips"
cd "$APP_DIR"

if [[ ! -f docker-compose.yml ]]; then
  curl -fsSL "$COMPOSE_URL" -o docker-compose.yml
  sed -i 's#ghcr.io/tphakala/birdnet-go:nightly#ghcr.io/tphakala/birdnet-go:latest#' docker-compose.yml
fi
# (Re)apply the bind address on every run, so changing it takes effect.
sed -i -E "s#^(\s*- \")([0-9.]+:)?(\\\$\{WEB_PORT:-8080\}:8080\")#\1${BIND_ADDR}:\3#" docker-compose.yml
if ! grep -Fq "\"${BIND_ADDR}:\${WEB_PORT:-8080}:8080\"" docker-compose.yml; then
  echo "Could not bind the web port to $BIND_ADDR; inspect $APP_DIR/docker-compose.yml" >&2
  exit 1
fi

touch .env
add_default() {
  grep -q "^$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env
}
set_env() {  # replace on every run, so a changed value takes effect
  { grep -v "^$1=" .env || true; printf '%s=%s\n' "$1" "$2"; } > .env.tmp
  mv .env.tmp .env
}
add_default WEB_PORT 8080
set_env TZ "$BIRDNET_TZ"
add_default BIRDNET_UID "$(id -u)"
add_default BIRDNET_GID "$(id -g)"
add_default AUDIO_GID "$AUDIO_GID"

if [[ ! -f docker-compose.override.yml ]]; then
  cat > docker-compose.override.yml <<'YAML'
services:
  birdnet-go:
    group_add:
      - "${AUDIO_GID}"
YAML
fi

docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
if [[ "$BIND_ADDR" == 127.0.0.1 ]]; then
  printf '\nOpen http://127.0.0.1:8080 and select the microphone in BirdNET-Go audio settings.\n'
else
  printf '\nOpen http://%s.local:8080 from your network and select the microphone in BirdNET-Go audio settings.\n' "$(hostname)"
fi     