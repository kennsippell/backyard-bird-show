#!/usr/bin/env bash
# Copies this project to a Pi and runs deploy/setup-pi.sh there.
#
#   deploy/push-to-pi.sh [user@host] [setup-pi.sh options]
#   deploy/push-to-pi.sh                              # birds@bird-saver.local
#   deploy/push-to-pi.sh birds@192.168.1.50 --skip-birdnet
#
# Only files git would track are sent, so secrets, config.toml, caches and the
# local venv stay on this computer. The copy lands in ~/bird-cards on the Pi.
set -Eeuo pipefail

HOST=birds@bird-saver.local
if [[ $# -gt 0 && "$1" != -* ]]; then HOST="$1"; shift; fi
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Reuse one SSH connection so the password is asked for only once.
CTL="$(mktemp -u "${TMPDIR:-/tmp}/bird-cards-ssh.XXXXXX")"
SSH=(ssh -o ControlMaster=auto -o ControlPath="$CTL" -o ControlPersist=120)
trap '"${SSH[@]}" -O exit "$HOST" 2>/dev/null || true' EXIT

echo "Copying project to $HOST:~/bird-cards"
git ls-files -z --cached --others --exclude-standard \
  | grep -zv 'egg-info' \
  | tar --null -T - -czf - \
  | "${SSH[@]}" "$HOST" 'rm -rf ~/bird-cards && mkdir ~/bird-cards && tar -xzf - -C ~/bird-cards'

echo "Running setup on $HOST (sudo will ask for your Pi password)"
"${SSH[@]}" -t "$HOST" sudo bash bird-cards/deploy/setup-pi.sh "$@"
