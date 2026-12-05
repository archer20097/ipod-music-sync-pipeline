#!/usr/bin/env python3
import os
import sys
import glob
import argparse
from pathlib import Path
import yt_dlp
from mutagen.id3 import ID3, TIT2, TPE1, TALB, TDRC, TRCK, APIC, TXXX, ID3NoHeaderError
from spotify_downloader import sanitize_filename, is_live_title, LIVE_PATTERN
from generate_playlists import build_m3u_files

from config import BASE_DIR, COOKIES_FILE, DENO_PATH, HISTORY_FILE, MUSIC_DIR, SONG_LIST_FILE

def extract_existing_metadata(mp3_path: Path) -> dict:
    meta = {
        "artist": "",
        "title": "",
        "album": "",
        "date": "",
        "track_num": "",
        "spotify_id": "",
        "apic": None,
    }
    try:
        tags = ID3(mp3_path)
        if "TPE1" in tags:
            meta["artist"] = str(tags["TPE1"])
        if "TIT2" in tags:
            meta["title"] = str(tags["TIT2"])
        if "TALB" in tags:
            meta["album"] = str(tags["TALB"])
        if "TDRC" in tags:
            meta["date"] = str(tags["TDRC"])
        if "TRCK" in tags:
            meta["track_num"] = str(tags["TRCK"])
        for frame in tags.getall("TXXX"):
            if frame.desc == "SPOTIFY_ID" and frame.text:
                meta["spotify_id"] = frame.text[0].strip()
        apics = tags.getall("APIC")
        if apics:
            meta["apic"] = apics[0]
    except Exception:
        pass

    if not meta["artist"] or not meta["title"]:
        if " - " in mp3_path.stem:
            a, t = mp3_path.stem.split(" - ", 1)
            meta["artist"] = meta["artist"] or a.strip()
            meta["title"] = meta["title"] or t.strip()
        else:
            meta["title"] = meta["title"] or mp3_path.stem
    return meta

def remove_line_matching(file_path: Path, needles: list[str]):
    if not file_path.exists():
        return
    clean_needles = [n.lower() for n in needles if n]
    lines = file_path.read_text(encoding="utf-8").splitlines()
    kept = [
        line for line in lines
        if not any(needle in line.lower() for needle in clean_needles)
    ]
    file_path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")

def append_tracking(artist_title: str, spotify_id: str = ""):
    hist_key = spotify_id if spotify_id else f"manual:{artist_title}"
    hist_entry = f"{spotify_id} | {artist_title}" if spotify_id else hist_key

    existing_hist = set()
    if HISTORY_FILE.exists():
        existing_hist = {
            l.split("|", 1)[0].strip()
            for l in HISTORY_FILE.read_text(encoding="utf-8").splitlines()
            if l.strip()
        }
    if hist_key not in existing_hist:
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(f"{hist_entry}\n")

    song_entry = f"{artist_title} | {spotify_id}" if spotify_id else artist_title
    existing_songs = set()
    if SONG_LIST_FILE.exists():
        existing_songs = {
            l.split("|", 1)[0].strip()
            for l in SONG_LIST_FILE.read_text(encoding="utf-8").splitlines()
            if l.strip()
        }
    if artist_title not in existing_songs:
        with open(SONG_LIST_FILE, "a", encoding="utf-8") as f:
            f.write(f"{song_entry}\n")

def download_from_mp3_meta(meta: dict, target_dir: Path, skip: int = 0) -> Path:
    primary_artist = meta["artist"].split(",")[0].strip() if meta["artist"] else "Unknown Artist"
    title = meta["title"] or "Unknown Title"
    safe_base = sanitize_filename(f"{primary_artist} - {title}")
    final_mp3 = target_dir / f"{safe_base}.mp3"
    outtmpl = str(target_dir / f"{safe_base}.%(ext)s")

    allow_live = bool(LIVE_PATTERN.search(title))
    def _no_live_filter(info, *, incomplete):
        if allow_live:
            return None
        if is_live_title(info.get("title") or ""):
            return "Skipping live performance video"
        return None

    for is_yt in (True, False):
        prefix = f"ytsearch{5 + skip}" if is_yt else f"scsearch{3 + skip}"
        search_query = f"{prefix}:{primary_artist} - {title}"
        ydl_opts = {
            "match_filter": _no_live_filter,
            "format": "bestaudio*/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "max_downloads": 1,
            "ignoreerrors": True,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "320",
            }],
        }
        if skip > 0:
            ydl_opts["playlist_items"] = f"{skip + 1}-{skip + 5}"
        if is_yt:
            if os.path.exists(DENO_PATH):
                ydl_opts["js_runtimes"] = {"deno": {"path": DENO_PATH}}
                ydl_opts["remote_components"] = ["ejs:github"]
            if COOKIES_FILE.exists():
                ydl_opts["cookiefile"] = str(COOKIES_FILE)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([search_query])
        except yt_dlp.utils.MaxDownloadsReached:
            pass

        if final_mp3.exists():
            break

    if not final_mp3.exists():
        for leftover in glob.glob(os.path.join(target_dir, f"{glob.escape(safe_base)}.*")):
            if not leftover.endswith(".mp3"):
                os.remove(leftover)
        raise FileNotFoundError(f"Failed to download replacement audio for: {safe_base}")

    try:
        tags = ID3(final_mp3)
    except ID3NoHeaderError:
        tags = ID3()

    tags.add(TIT2(encoding=3, text=title))
    if meta["artist"]:
        tags.add(TPE1(encoding=3, text=meta["artist"]))
    if meta["album"]:
        tags.add(TALB(encoding=3, text=meta["album"]))
    if meta["date"]:
        tags.add(TDRC(encoding=3, text=meta["date"]))
    if meta["track_num"]:
        tags.add(TRCK(encoding=3, text=meta["track_num"]))
    if meta["apic"]:
        tags.add(meta["apic"])
    if meta["spotify_id"]:
        tags.add(TXXX(encoding=3, desc="SPOTIFY_ID", text=meta["spotify_id"]))
    tags.save(final_mp3, v2_version=3)

    append_tracking(safe_base, meta["spotify_id"])
    return final_mp3

def main():
    parser = argparse.ArgumentParser(
        description="Re-download a song directly using an existing MP3's metadata & folder."
    )
    parser.add_argument(
        "--skip", type=int, default=0,
        help="Skip the top N search results (useful if #1 was the bad video, e.g. --skip 1)"
    )
    parser.add_argument("query", nargs="+", help="Part of the song or artist filename")
    args = parser.parse_args()

    query = " ".join(args.query).strip()
    matches = sorted([
        p for p in MUSIC_DIR.rglob("*.mp3")
        if query.lower() in p.name.lower()
    ])

    if not matches:
        print(f"No MP3 files found in {MUSIC_DIR} matching '{query}'.")
        sys.exit(1)

    print(f"Found {len(matches)} matching file(s):")
    for idx, p in enumerate(matches, 1):
        print(f"  [{idx}] {p.relative_to(MUSIC_DIR)}")

    choice = input("Select number to re-download (or 'a' for all, 'q' to cancel): ").strip().lower()
    if choice == "q" or not choice:
        print("Cancelled.")
        return

    selected = matches if choice == "a" else [matches[int(choice) - 1]]

    for mp3_path in selected:
        meta = extract_existing_metadata(mp3_path)
        target_dir = mp3_path.parent
        print(f"\n-> Target: {mp3_path.relative_to(MUSIC_DIR)}")
        print(f"   Extracted Metadata: {meta['artist']} - {meta['title']} (Album: {meta['album'] or 'N/A'})")

        mp3_path.unlink(missing_ok=True)
        needles = [mp3_path.stem]
        if meta["spotify_id"]:
            needles.append(meta["spotify_id"])
        remove_line_matching(HISTORY_FILE, needles)
        remove_line_matching(SONG_LIST_FILE, needles)

        new_file = download_from_mp3_meta(meta, target_dir, skip=args.skip)
        print(f"   Re-downloaded & re-tagged: {new_file.relative_to(MUSIC_DIR)}")

    build_m3u_files()
    print("Done.")

if __name__ == "__main__":
    main()
