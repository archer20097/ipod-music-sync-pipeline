ipod music pipeline

made this for my 5th gen ipod (dual booting stock apple os + rockbox) so i dont have to duplicate my music library twice.

uses yt-dlp + mutagen instead of savify so it doesnt hit spotify rate limits.

what each script does:
- sync_permanent.py - downloads liked songs + playlists from spotify into ~/Music/MyMusic/
- daily_rotation.py - grabs 50 daily discovery tracks from listenbrainz into ~/downloads/daily_rotation/
- sync_ipod_safe.sh - mounts ipod, syncs scrobbles, copies mp3s once, updates both apple itunesdb and rockbox .m3u playlists, then unmounts
- listenbrainz_sync.py - scrobbles rockbox + apple os plays to listenbrainz (anything from daily rotation played 3+ times gets saved to Liked_Songs/)
- add_song.py - grab a single spotify link or search and drop it in a folder
- redownload.py - re-rip a bad mp3 using its embedded spotify id
- generate_playlists.py - rebuilds .m3u playlists

setup:
1. install ffmpeg, python3-venv, and deno:
sudo apt update && sudo apt install -y ffmpeg python3-venv
curl -fsSL [https://deno.land/install.sh](https://deno.land/install.sh) | sh

2. make venv & install packages:
python3 -m venv venv
./venv/bin/pip install -r requirements.txt

3. set up .env:
cp .env.example .env
nano .env
put in your spotify keys, playlist ids (FolderName:PlaylistID), and listenbrainz username/token. any spotify playlist starting with IPod - gets picked up automatically too. (if youtube ever throws 403s, drop a cookies.txt in here or run a bgutil po-token server).

4. test it:
./venv/bin/python3 sync_permanent.py
./venv/bin/python3 daily_rotation.py

auto-run daily (cron):
runs discovery at 6am and library sync at 6:30am:
0 6 * * * /path/to/ipod-pipeline/venv/bin/python3 /path/to/ipod-pipeline/daily_rotation.py >> /path/to/ipod-pipeline/cron.log 2>&1
30 6 * * * /path/to/ipod-pipeline/venv/bin/python3 /path/to/ipod-pipeline/sync_permanent.py >> /path/to/ipod-pipeline/cron.log 2>&1

auto-sync when plugging in ipod (optional):
if you're on ubuntu/debian and want it to sync automatically when plugged into usb, set up a udev rule + systemd service pointing to sync_ipod_safe.sh using your ipod's fat32 uuid (lsblk -f).
