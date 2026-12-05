#!/usr/bin/env bash
set -euo pipefail

MOUNTPOINT="${1:-/mnt/ipod}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$SCRIPT_DIR/venv/bin/python3"

if [ ! -d "$MOUNTPOINT/iPod_Control" ]; then
    echo "Error: iPod not mounted at $MOUNTPOINT"
    exit 1
fi

"$PYTHON" -u "$SCRIPT_DIR/listenbrainz_sync.py" "$MOUNTPOINT"
rm -rf "$MOUNTPOINT/Music"
"$PYTHON" -u "$SCRIPT_DIR/sync_itunesdb.py" "$MOUNTPOINT"
