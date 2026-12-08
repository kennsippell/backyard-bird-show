#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="$HOME/birdnet-go-app"
COMPOSE_URL="https://raw.githubusercontent.com/tphakala/birdnet-go/main/Docker/docker-compose.yml"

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
  sed -i \
    -e 's#ghcr.io/tphakala/birdnet-go:nightly#ghcr.io/tphakala/birdnet-go:latest#' \
    -e 's#      - "${WEB_PORT:-8080}:8080"#      - "127.0.0.1:${WEB_PORT:-8080}:8080"#' \
    docker-compose.yml
fi
if ! grep -Fq '127.0.0.1:${WEB_PORT:-8080}:8080' docker-compose.yml; then
  echo "Compose file is not bound to localhost; inspect $APP_DIR/docker-compose.yml" >&2
  exit 1
fi

  touch .env
add_default() {
  grep -q "^$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env
}
add_default WEB_PORT 8080
add_default TZ America/Winnipeg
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
printf '\nOpen http://127.0.0.1:8080 and select the microphone in BirdNET-Go audio settings.\n'     