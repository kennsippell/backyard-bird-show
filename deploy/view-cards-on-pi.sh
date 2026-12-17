#!/usr/bin/env bash
# Copies the current cards from a Pi to this computer and opens them.
#
#   deploy/view-cards-on-pi.sh [user@host] [local-dir]
#   deploy/view-cards-on-pi.sh                       # birds@bird-saver.local -> ~/bird-cards-preview
#   deploy/view-cards-on-pi.sh birds@192.168.1.50 ~/kenora-cards
#
# The local folder is a mirror of what the frame would show: old card PNGs in
# it are removed first, so cards that expired on the Pi disappear here too.
# Read-only on the Pi; needs no sudo.
set -Eeuo pipefail

for arg in "$@"; do
  [[ "$arg" == -* ]] && { sed -n '2,10p' "$0"; exit 2; }   # options aren't supported; show usage
done
HOST="${1:-birds@bird-saver.local}"
DEST="${2:-$HOME/bird-cards-preview}"
REMOTE_DIR=/srv/bird-cards/output

mkdir -p "$DEST"
# Only remove PNGs, so pointing this at a folder with other files is harmless.
find "$DEST" -maxdepth 1 -type f -name '*.png' -delete

echo "Copying cards from $HOST:$REMOTE_DIR to $DEST"
# The remote glob is expanded by the Pi's shell. Copying the files (not the
# folder) avoids scp nesting an extra output/ folder on the second run.
if ! scp -q "$HOST:$REMOTE_DIR/*.png" "$DEST/"; then
  echo "No cards copied: the Pi may be unreachable, or no cards exist yet." >&2
  echo "Run deploy/run-on-pi.sh to generate them." >&2
  exit 1
fi

ls -1 "$DEST"/*.png
if command -v xdg-open >/dev/null; then
  xdg-open "$DEST" >/dev/null 2>&1 &
else
  echo "Open $DEST to view the cards."
fi
