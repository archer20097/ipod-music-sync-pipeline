#!/bin/bash
# Usage: ./ipod-sync.sh
# Put this next to the ipod_timesync binary.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
IPOD_ID="05ac:1209"

# 1. Find the mounted iPod (the volume that has a .rockbox folder).
vol=""
for v in /Volumes/*; do
    if [ -d "$v/.rockbox" ]; then vol="$v"; break; fi
done

# 2. Unmount its whole disk, if it is mounted.
if [ -n "$vol" ]; then
    whole=$(diskutil info "$vol" | awk -F': *' '/Part of Whole/ {print $2}')
    if [ -z "$whole" ]; then
        echo "Could not work out the disk for $vol" >&2
        exit 1
    fi
    echo "Unmounting /dev/$whole ($vol)..."
    if ! diskutil unmountDisk "/dev/$whole"; then
        echo "Unmount failed. Something may be using the iPod (Finder window, Spotlight)." >&2
        exit 1
    fi
    sleep 1
else
    echo "No mounted iPod found; assuming it is already unmounted."
fi

# 3. Sync the clock.
sudo "$HERE/ipod_timesync" "$IPOD_ID"
