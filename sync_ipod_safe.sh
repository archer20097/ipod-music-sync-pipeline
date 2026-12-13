#!/usr/bin/env bash
set -euo pipefail

MOUNTPOINT="${1:-/mnt/ipod}"

if [[ "$(uname -s)" == "Darwin" ]]; then
    MOUNTPOINT="${1:-/Volumes/IPOD}"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -f "$SCRIPT_DIR/venv/bin/activate" ]; then
    source "$SCRIPT_DIR/venv/bin/activate"
elif [ -f "$SCRIPT_DIR/bin/activate" ]; then
    source "$SCRIPT_DIR/bin/activate"
fi

if [ ! -d "$MOUNTPOINT/iPod_Control" ]; then
    echo "Error: iPod not mounted at $MOUNTPOINT"
    exit 1
fi

python3 -u "$SCRIPT_DIR/listenbrainz_sync.py" "$MOUNTPOINT"
rm -rf "$MOUNTPOINT/Music"
python3 -u "$SCRIPT_DIR/sync_itunesdb.py" "$MOUNTPOINT"

if [[ "$(uname -s)" == "Darwin" ]]; then
    dot_clean "$MOUNTPOINT"
    if [ -x "$SCRIPT_DIR/time_sync/ipod_timesync" ]; then
        sudo "$SCRIPT_DIR/time_sync/ipod_timesync"
    fi
fi
