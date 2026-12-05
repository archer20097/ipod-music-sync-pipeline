#!/usr/bin/env python3
import os
import sys
import argparse
from pathlib import Path
import requests
import spotipy
from spotipy.oauth2 import SpotifyOAuth
import yt_dlp
from mutagen.id3 import ID3, TIT2, TPE1, TALB, TDRC, APIC, ID3NoHeaderError
from config import CACHE_FILE, COOKIES_FILE, DENO_PATH, HISTORY_FILE, LIKED_DIR as LIKED_SONGS_DIR, MUSIC_DIR as BASE_MYMUSIC, SONG_LIST_FILE
from spotify_downloader import download_and_tag_track, sanitize_filename, _resize_cover_art, is_live_title, LIVE_PATTERN
from generate_playlists import build_m3u_files

def append_history(entry):
    existing = set()
    if HISTORY_FILE.exists():
        existing = set(HISTORY_FILE.read_text(encoding="utf-8").splitlines())
    if entry not in existing:
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(f"{entry}\n")

def record_song_name(artist_title):
    existing = set()
    if SONG_LIST_FILE.exists():
        existing = set(SONG_LIST_FILE.read_text(encoding="utf-8").splitlines())
    if artist_title not in existing:
        with open(SONG_LIST_FILE, "a", encoding="utf-8") as f:
            f.write(f"{artist_title}\n")

def parse_artist_title(info):
    raw_title = (info.get("track") or info.get("title") or "Unknown").strip()
    uploader = (info.get("artist") or info.get("uploader") or info.get("channel") or "Unknown Artist").strip()
    for suffix in [" - Topic", "VEVO", " Official"]:
        if uploader.endswith(suffix):
            uploader = uploader[: -len(suffix)].strip()

    if " - " in raw_title and not info.get("track"):
        parts = raw_title.split(" - ", 1)
        artist = parts[0].strip()
        title = parts[1].strip()
    else:
        artist = uploader
        title = raw_title

    for tag in ["(Official Video)", "[Official Video]", "(Official Audio)", "[Official Audio]", "(Lyrics)", "[Lyrics]", "(Audio)"]:
        title = title.replace(tag, "").strip()
    return artist, title

def tag_and_finalize_yt_entry(info, output_dir):
    if not info:
        return False
    video_id = info.get("id", "")
    artist, title = parse_artist_title(info)
    album = (info.get("album") or "YouTube").strip()
    upload_date = str(info.get("upload_date") or "")
    year = upload_date[:4] if len(upload_date) >= 4 and upload_date[:4].isdigit() else ""
    thumb_url = info.get("thumbnail")

    clean_filename = sanitize_filename(f"{artist} - {title}.mp3")
    final_mp3 = output_dir / clean_filename

    temp_mp3 = output_dir / f"{video_id}.mp3"
    if not temp_mp3.exists():
        return False

    if final_mp3.exists() and temp_mp3 != final_mp3:
        temp_mp3.unlink()
    else:
        temp_mp3.rename(final_mp3)

    try:
        tags = ID3(final_mp3)
    except ID3NoHeaderError:
        tags = ID3()

    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.add(TALB(encoding=3, text=album))
    if year:
        tags.add(TDRC(encoding=3, text=year))

    if thumb_url:
        try:
            img_data = requests.get(thumb_url, timeout=10).content
            img_data = _resize_cover_art(img_data, max_size=500)
            tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=img_data))
        except Exception as e:
            print(f"Thumbnail embed failed: {e}")

    tags.save(final_mp3, v2_version=3)
    append_history(f"yt:{video_id}" if video_id else f"manual:{artist} - {title}")
    record_song_name(f"{artist} - {title}")
    print(f"Downloaded & tagged into {output_dir.name}/: {clean_filename}")
    return True

def run_ytdlp_smart(query, output_dir, is_playlist=False, use_soundcloud=False):
    output_dir.mkdir(parents=True, exist_ok=True)
    is_url = query.startswith("http://") or query.startswith("https://")
    if is_url:
        target = query
    else:
        prefix = "scsearch3" if use_soundcloud else "ytsearch5"
        target = f"{prefix}:{query}"

    allow_live = bool(LIVE_PATTERN.search(query))
    def _no_live_filter(info, *, incomplete):
        if allow_live or is_url:
            return None
        if is_live_title(info.get("title") or ""):
            return "Skipping live performance video"
        return None

    ydl_opts = {
        "format": "bestaudio*/best",
        "outtmpl": str(output_dir / "%(id)s.%(ext)s"),
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "320",
        }],
        "match_filter": _no_live_filter,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "js_runtimes": {"deno": {"path": DENO_PATH}},
        "remote_components": ["ejs:github"],
    }
    if not is_playlist:
        ydl_opts["max_downloads"] = 1
        ydl_opts["noplaylist"] = True

    if COOKIES_FILE.exists():
        ydl_opts["cookiefile"] = str(COOKIES_FILE)
    elif not use_soundcloud:
        ydl_opts["extractor_args"] = {"youtube": {"player_client": ["android_vr", "web"]}}

    captured_entries = []
    def _capture_hook(d):
        if d.get("status") == "finished" and d.get("info_dict"):
            captured_entries.append(d["info_dict"])

    ydl_opts["progress_hooks"] = [_capture_hook]
    info = None
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target, download=True)
    except yt_dlp.utils.MaxDownloadsReached:
        pass
    except Exception as e:
        print(f"yt-dlp extraction error: {e}")
        return False

    entries = []
    if info:
        entries = info.get("entries") if "entries" in info else [info]
    if not entries:
        entries = captured_entries

    any_ok = False
    for entry in entries:
        if tag_and_finalize_yt_entry(entry, output_dir):
            any_ok = True
    return any_ok

def process_query(query, sp, custom_dest_dir=None):
    if "spotify.com/album/" in query or "spotify:album:" in query:
        album_id = query.split("album/")[-1].split("?")[0].split(":")[-1]
        album_info = sp.album(album_id)
        artist_name = album_info["artists"][0]["name"] if album_info.get("artists") else "Unknown Artist"
        album_name = album_info.get("name", "Unknown Album")
        target_dir = custom_dest_dir or (BASE_MYMUSIC / sanitize_filename(f"{artist_name} - {album_name}"))
        target_dir.mkdir(parents=True, exist_ok=True)
        results = sp.album_tracks(album_id)
        tracks = results.get("items", [])
        while results.get("next"):
            results = sp.next(results)
            tracks.extend(results.get("items", []))
        for track in tracks:
            full_track = sp.track(track["id"])
            if download_and_tag_track(full_track, target_dir):
                append_history(full_track["id"])

    elif "spotify.com/playlist/" in query or "spotify:playlist:" in query:
        playlist_id = query.split("playlist/")[-1].split("?")[0].split(":")[-1]
        playlist_info = sp.playlist(playlist_id, fields="name")
        target_dir = custom_dest_dir or (BASE_MYMUSIC / sanitize_filename(playlist_info.get("name", "Manual_Playlist")))
        target_dir.mkdir(parents=True, exist_ok=True)
        results = sp.playlist_items(playlist_id)
        while results:
            for item in results["items"]:
                t = item.get("track") or item.get("item")
                if t and t.get("id"):
                    if download_and_tag_track(t, target_dir):
                        append_history(t["id"])
            results = sp.next(results) if results.get("next") else None

    elif "spotify.com/track/" in query or (len(query) == 22 and " " not in query):
        track_id = query.split("track/")[-1].split("?")[0]
        track = sp.track(track_id)
        dest_dir = custom_dest_dir or LIKED_SONGS_DIR
        dest_dir.mkdir(parents=True, exist_ok=True)
        if download_and_tag_track(track, dest_dir):
            append_history(track_id)

    elif ("youtube.com/playlist" in query or "music.youtube.com/playlist" in query) and "list=" in query:
        with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True}) as ydl:
            meta = ydl.extract_info(query, download=False)
        pl_title = sanitize_filename((meta or {}).get("title") or "YouTube_Playlist")
        target_dir = custom_dest_dir or (BASE_MYMUSIC / pl_title)
        run_ytdlp_smart(query, target_dir, is_playlist=True, use_soundcloud=False)

    else:
        dest_dir = custom_dest_dir or LIKED_SONGS_DIR
        if not run_ytdlp_smart(query, dest_dir, is_playlist=False, use_soundcloud=False):
            print("YouTube extraction failed. Trying SoundCloud fallback...")
            run_ytdlp_smart(query, dest_dir, is_playlist=False, use_soundcloud=True)

def main():
    parser = argparse.ArgumentParser(
        description="Download tracks, albums, or playlists into MyMusic (defaults to Liked_Songs)."
    )
    parser.add_argument(
        "-p", "--playlist",
        help="Target playlist/folder name under ~/Music/MyMusic/ (defaults to Liked_Songs)"
    )
    parser.add_argument(
        "queries",
        nargs="+",
        help="One or more Spotify/YouTube URLs or 'Artist - Title' search queries"
    )
    args = parser.parse_args()

    custom_dest_dir = None
    if args.playlist:
        folder_name = sanitize_filename(args.playlist.strip().replace(" ", "_"))
        custom_dest_dir = BASE_MYMUSIC / folder_name
        print(f"Target playlist folder: {custom_dest_dir}")

    sp = spotipy.Spotify(auth_manager=SpotifyOAuth(
        client_id=os.getenv("SPOTIPY_CLIENT_ID"),
        client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
        redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI"),
        scope="playlist-read-private user-library-read",
        cache_path=str(CACHE_FILE)
    ))
    for raw_q in args.queries:
        query = raw_q.strip()
        if query:
            process_query(query, sp, custom_dest_dir=custom_dest_dir)
    build_m3u_files()

if __name__ == "__main__":
    main()
