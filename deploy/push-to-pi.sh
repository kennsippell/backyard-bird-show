#!/usr/bin/env bash
# Copies this project and a site config to a Pi and runs deploy/setup-pi.sh there.
#
#   deploy/push-to-pi.sh [user@host] [--config FILE] [setup-pi.sh options]
#   deploy/push-to-pi.sh                              # birds@bird-saver.local, config.toml
#   deploy/push-to-pi.sh birds@192.168.1.50 --config kenora.toml --skip-birdnet
#
# FILE (default config.toml) becomes the Pi's /etc/bird-cards/site.toml, with
# [paths] changed to the Pi's folders; its timezone becomes the Pi's timezone.
# Otherwise only files git would track are sent, so secrets, caches and the
# local venv stay on this computer. The copy lands in ~/bird-cards on the Pi.
set -Eeuo pipefail

HOST=birds@bird-saver.local
if [[ $# -gt 0 && "$1" != -* ]]; then HOST="$1"; shift; fi
cd "$(dirname "${BASH_SOURCE[0]}")/.."

CONFIG=config.toml
SETUP_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --config) [[ $# -ge 2 ]] || { echo "--config needs a file" >&2; exit 1; }; CONFIG="$2"; shift ;;
    *) SETUP_ARGS+=("$1") ;;
  esac
  shift
done
[[ -f "$CONFIG" ]] || { echo "Site config not found: $CONFIG (copy config.example.toml and edit it)" >&2; exit 1; }

# Reuse one SSH connection so the password is asked for only once.
CTL="$(mktemp -u "${TMPDIR:-/tmp}/bird-cards-ssh.XXXXXX")"
SSH=(ssh -o ControlMaster=auto -o ControlPath="$CTL" -o ControlPersist=120)
trap '"${SSH[@]}" -O exit "$HOST" 2>/dev/null || true' EXIT

echo "Copying project to $HOST:~/bird-cards"
git ls-files -z --cached --others --exclude-standard \
  | grep -zv 'egg-info' \
  | tar --null -T - -czf - \
  | "${SSH[@]}" "$HOST" 'rm -rf ~/bird-cards && mkdir ~/bird-cards && tar -xzf - -C ~/bird-cards'
echo "Copying $CONFIG to $HOST:~/bird-cards/site.toml"
"${SSH[@]}" "$HOST" 'umask 077 && cat > ~/bird-cards/site.toml' < "$CONFIG"

echo "Running setup on $HOST (sudo will ask for your Pi password)"
"${SSH[@]}" -t "$HOST" sudo bash bird-cards/deploy/setup-pi.sh --config bird-cards/site.toml "${SETUP_ARGS[@]}"
