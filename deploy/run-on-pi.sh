#!/usr/bin/env bash
# Runs the nightly bird-cards job on a Pi now, showing its log as it runs.
#
#   deploy/run-on-pi.sh [user@host]      # default: birds@bird-saver.local
#
# Starts the same systemd service the 00:05 timer starts, so it uses the Pi's
# real config, secrets and cache. Exits non-zero if the run fails.
set -Eeuo pipefail

HOST="${1:-birds@bird-saver.local}"

# Executed on the Pi as root.
REMOTE=$(cat <<'EOF'
set -euo pipefail
unit=bird-cards.service
state() { systemctl show -p "$1" --value "$unit"; }

since=$(date '+%Y-%m-%d %H:%M:%S')
if [[ $(state SubState) == auto-restart ]]; then
  # An earlier run failed and is waiting to retry; cancel that and run now.
  echo "A failed run was waiting to retry; running it now instead."
  systemctl stop "$unit"
fi
systemctl reset-failed "$unit" 2>/dev/null || true
if [[ $(state ActiveState) == activating ]]; then
  echo "A run is already in progress; following it."
else
  systemctl start --no-block "$unit"
fi
journalctl -u "$unit" --since "$since" -f -o short-iso --no-hostname &
follower=$!
trap 'kill $follower 2>/dev/null || true' EXIT

sleep 2
# 'activating' while running; 'auto-restart' means it failed and will retry.
while [[ $(state ActiveState) == activating && $(state SubState) != auto-restart ]]; do
  sleep 1
done
sleep 1

echo
result=$(state Result)
if [[ $(state SubState) == auto-restart || $result != success ]]; then
  echo "FAILED (result: $result, exit status: $(state ExecMainStatus)); see the log above."
  if [[ $(state SubState) == auto-restart ]]; then
    echo "systemd will retry automatically in 5 minutes; to cancel: sudo systemctl stop $unit"
  fi
  exit 1
fi
echo "Succeeded. Cards now in /srv/bird-cards/output:"
ls -1 /srv/bird-cards/output
EOF
)

echo "Running bird-cards on $HOST (sudo may ask for your Pi password)"
ssh -t "$HOST" "sudo bash -c $(printf '%q' "$REMOTE")"
