#!/usr/bin/env bash
set -euo pipefail

MOUNTPOINT="${1:-/mnt/IPOD}"

if [[ "$(uname -s)" == "Darwin" ]]; then
    MOUNTPOINT="${1:-/Volumes/IPOD}"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

source $SCRIPT_DIR/bin/activate

if [ ! -d "$MOUNTPOINT/iPod_Control" ]; then
    echo "Error: iPod not mounted at $MOUNTPOINT"
    exit 1
fi

python3 -u "$SCRIPT_DIR/listenbrainz_sync.py" "$MOUNTPOINT"
rm -rf "$MOUNTPOINT/iPod_Control/Music"
python3 -u "$SCRIPT_DIR/sync_itunesdb.py" "$MOUNTPOINT"

if [[ "$(uname -s)" == "Darwin" ]]; then
    dot_clean "$MOUNTPOINT"
    sudo ./time_sync/ipod_timesync #this will unmount the ipod and sync time
fi
