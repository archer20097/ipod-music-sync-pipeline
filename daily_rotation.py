#!/usr/bin/env python3
import os
import shutil
from config import DAILY_DIR
from generate_playlists import build_navidrome_m3u_files
from listenbrainz_sync import fetch_listenbrainz_recommendations
from spotify_downloader import download_and_tag_track

TRACK_LIMIT = int(os.getenv("DAILY_TRACK_LIMIT", "50"))


def main():
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    for item in DAILY_DIR.iterdir():
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()

    selected = fetch_listenbrainz_recommendations(limit=TRACK_LIMIT)
    if not selected:
        print("No recommendations returned from ListenBrainz. Check LISTENBRAINZ_USERNAME in .env.")
        return

    print(f"Downloading {len(selected)} ListenBrainz tracks into {DAILY_DIR}...")
    for idx, track in enumerate(selected, 1):
        try:
            download_and_tag_track(track, DAILY_DIR)
            print(f"[{idx}/{len(selected)}] OK: {track.get('name', 'Unknown')}")
        except Exception as e:
            print(f"[{idx}/{len(selected)}] Skip: {e}")

    build_navidrome_m3u_files()


if __name__ == "__main__":
    main()
