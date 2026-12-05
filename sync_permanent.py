#!/usr/bin/env python3
import os
import re
import time
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from config import CACHE_FILE, COOKIES_FILE, HISTORY_FILE, LIKED_DIR, MUSIC_DIR, PERMANENT_PLAYLISTS
from generate_playlists import build_m3u_files
from spotify_downloader import download_and_tag_track, sanitize_filename


def load_history() -> set[str]:
    if not HISTORY_FILE.exists():
        return set()
    return {
        line.split("|", 1)[0].strip()
        for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def append_history(track_id: str, label: str = ""):
    entry = f"{track_id} | {label}" if label else track_id
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(f"{entry}\n")


def setup_spotify():
    scope = "playlist-read-private playlist-read-collaborative user-library-read"
    return spotipy.Spotify(
        auth_manager=SpotifyOAuth(
            client_id=os.getenv("SPOTIPY_CLIENT_ID"),
            client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
            redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI", "http://127.0.0.1:8888/callback"),
            scope=scope,
            cache_path=str(CACHE_FILE),
        )
    )


def discover_ipod_playlists(sp) -> dict[str, str]:
    targets = dict(PERMANENT_PLAYLISTS)
    known_ids = set(targets.values())
    try:
        results = sp.current_user_playlists(limit=50)
        while results:
            for item in results.get("items", []):
                name = item.get("name", "")
                pid = item.get("id", "")
                if pid and pid not in known_ids and re.match(r"^ipod\s*-\s*", name, re.IGNORECASE):
                    clean_name = re.sub(r"^ipod\s*-\s*", "", name, flags=re.IGNORECASE).strip()
                    folder_name = sanitize_filename(clean_name).replace(" ", "_") or pid
                    targets[folder_name] = pid
                    known_ids.add(pid)
            results = sp.next(results) if results.get("next") else None
    except Exception as e:
        print(f"[WARN] Could not scan playlists for 'iPod - ' prefix: {e}")
    return targets


def process_track_list(tracks, target_dir, history: set[str]) -> int:
    target_dir.mkdir(parents=True, exist_ok=True)
    added = 0
    for track in tracks:
        track_id = track["id"]
        if track_id in history:
            continue
        try:
            if download_and_tag_track(track, target_dir):
                artists = ", ".join(a.get("name", "") for a in track.get("artists", []) if a.get("name"))
                label = f"{artists} - {track.get('name', '')}".strip(" -")
                append_history(track_id, label)
                history.add(track_id)
                added += 1
        except Exception as e:
            print(f"[SKIP] {track.get('name', track_id)}: {e}")
    return added


def main():
    history = load_history()
    sp = setup_spotify()

    try:
        results = sp.current_user_saved_tracks(limit=50)
        liked_tracks = []
        while results:
            for item in results["items"]:
                t = item.get("track") or item.get("item")
                if t and t.get("id"):
                    liked_tracks.append(t)
            results = sp.next(results) if results.get("next") else None
        count = process_track_list(liked_tracks, LIKED_DIR, history)
        print(f"[Liked_Songs] +{count} new tracks")
    except Exception as e:
        print(f"[WARN] Liked Songs failed: {e}")

    for folder_name, playlist_id in discover_ipod_playlists(sp).items():
        pl_dir = MUSIC_DIR / folder_name
        try:
            results = sp.playlist_items(playlist_id, limit=100)
            pl_tracks = []
            while results:
                for item in results["items"]:
                    t = item.get("track") or item.get("item")
                    if t and t.get("id"):
                        pl_tracks.append(t)
                results = sp.next(results) if results.get("next") else None
            count = process_track_list(pl_tracks, pl_dir, history)
            print(f"[{folder_name}] +{count} new tracks")
        except Exception as e:
            print(f"[WARN] Skipping '{folder_name}' ({playlist_id}): {e}")

    build_m3u_files()
    if not COOKIES_FILE.exists():
        print("[WARN] cookies.txt not found (YouTube downloads may hit 403s)")
    elif (time.time() - COOKIES_FILE.stat().st_mtime) / 86400 > 30:
        print("[WARN] cookies.txt is over 30 days old")


if __name__ == "__main__":
    main()
