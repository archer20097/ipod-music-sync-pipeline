#!/usr/bin/env python3
import glob
import io
import os
import re
from pathlib import Path
import requests
import yt_dlp
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TDRC, TIT2, TPE1, TRCK, TXXX
from PIL import Image
from config import COOKIES_FILE, DENO_PATH, SONG_LIST_FILE

LIVE_PATTERN = re.compile(
    r'(\([Ll]ive[^)]*\)|\[[Ll]ive[^\]]*\]|\([^)]*\b[Ll]ive\)|\[[^\]]*\b[Ll]ive\]|-\s*[Ll]ive\b|\b[Ll]ive\s+(at|from|in|on|version|session|performance|concert|tour|unplugged)\b)',
    re.IGNORECASE,
)


def is_live_title(title: str, album: str = "") -> bool:
    if not title:
        return False
    if LIVE_PATTERN.search(str(title)):
        return True
    if album and re.search(
        r'(\([Ll]ive[^)]*\)|\[[Ll]ive[^\]]*\]|-\s*[Ll]ive\b|\b[Ll]ive\s+(at|from|in|on|album|version|session)\b)',
        str(album),
        re.IGNORECASE,
    ):
        return True
    return False


def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()


def record_song_name(display_name: str, track_id: str = ""):
    entry = f"{display_name} | {track_id}" if track_id else display_name
    existing = set()
    if SONG_LIST_FILE.exists():
        existing = {line.split("|", 1)[0].strip() for line in SONG_LIST_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    if display_name not in existing:
        with open(SONG_LIST_FILE, "a", encoding="utf-8") as f:
            f.write(f"{entry}\n")


def _resize_cover_art(img_bytes: bytes, max_size: int = 500) -> bytes:
    try:
        with Image.open(io.BytesIO(img_bytes)) as img:
            img = img.convert("RGB")
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85, optimize=True)
            return buf.getvalue()
    except Exception:
        return img_bytes


def _run_ytdlp(search_query: str, outtmpl: str, is_youtube: bool = True):
    allow_live = bool(LIVE_PATTERN.search(search_query))

    def _no_live_filter(info, *, incomplete):
        if allow_live:
            return None
        if LIVE_PATTERN.search(info.get("title") or ""):
            return "Skipping live performance video"
        return None

    ydl_opts = {
        "match_filter": _no_live_filter,
        "format": "bestaudio*/best",
        "format_sort": ["abr", "acodec:opus", "acodec:aac"],
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": not search_query.startswith("https://music.youtube.com/search"),
        "playlist_items": "1-5",
        "max_downloads": 1,
        "ignoreerrors": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "320",
            }
        ],
    }
    if is_youtube:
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


def download_and_tag_track(track: dict, output_dir: Path | str) -> str:
    output_dir = str(output_dir)
    track_id = track.get("id", "")
    title = track.get("name", "Unknown Title")
    artists = [a.get("name", "") for a in track.get("artists", []) if a.get("name")]
    primary_artist = artists[0] if artists else "Unknown Artist"
    artist_str = ", ".join(artists) if artists else "Unknown Artist"
    album = track.get("album", {})
    album_name = album.get("name", "")
    release_date = album.get("release_date", "")
    track_num = str(track.get("track_number", ""))
    images = album.get("images", [])
    cover_url = images[0]["url"] if images else None

    safe_base = sanitize_filename(f"{primary_artist} - {title}")
    final_mp3 = os.path.join(output_dir, f"{safe_base}.mp3")
    if os.path.exists(final_mp3):
        record_song_name(safe_base, track_id)
        return final_mp3

    from urllib.parse import quote_plus
    ytm_query = quote_plus(f"{primary_artist} - {title}")

    outtmpl = os.path.join(output_dir, f"{safe_base}.%(ext)s")
    _run_ytdlp(f"https://music.youtube.com/search?q={ytm_query}#songs", outtmpl, is_youtube=True)

    if not os.path.exists(final_mp3):
        _run_ytdlp(f"ytsearch5:{primary_artist} - {title}", outtmpl, is_youtube=True)

    if not os.path.exists(final_mp3):
        _run_ytdlp(f"scsearch3:{primary_artist} - {title}", outtmpl, is_youtube=False)

    if not os.path.exists(final_mp3):
        for leftover in glob.glob(os.path.join(output_dir, f"{glob.escape(safe_base)}.*")):
            if not leftover.endswith(".mp3"):
                os.remove(leftover)
        raise FileNotFoundError(f"No audio match found for: {safe_base}")

    try:
        tags = ID3(final_mp3)
    except ID3NoHeaderError:
        tags = ID3()

    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist_str))
    if album_name:
        tags.add(TALB(encoding=3, text=album_name))
    if release_date:
        tags.add(TDRC(encoding=3, text=release_date))
    if track_num:
        tags.add(TRCK(encoding=3, text=track_num))

    if cover_url:
        try:
            resp = requests.get(cover_url, timeout=10)
            if resp.status_code == 200:
                tags.add(
                    APIC(
                        encoding=3,
                        mime="image/jpeg",
                        type=3,
                        desc="Cover",
                        data=_resize_cover_art(resp.content, max_size=500),
                    )
                )
        except Exception:
            pass

    if track_id:
        tags.add(TXXX(encoding=3, desc="SPOTIFY_ID", text=track_id))
    tags.save(final_mp3, v2_version=3)
    record_song_name(safe_base, track_id)
    return final_mp3
