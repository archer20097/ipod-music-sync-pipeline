import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

HOME = Path.home()
OWNERS_NAME = Path(os.getenv("OWNERS_NAME", "SOMEONE"))
MUSIC_DIR = Path(os.getenv("MUSIC_DIR", HOME / "Music" / "MyMusic"))
LOCAL_MUSIC_DIR = Path(os.getenv("LOCAL_MUSIC_DIR", HOME / "Music" / "LocalMusic"))
DOWNLOADS_DIR = Path(os.getenv("DOWNLOADS_DIR", HOME / "downloads"))

DAILY_DIR = DOWNLOADS_DIR / "daily_rotation"
PLAYLISTS_DIR = DOWNLOADS_DIR / "playlists"
NAVIDROME_PLAYLISTS_DIR = Path(os.getenv("NAVIDROME_PLAYLISTS_DIR", HOME / "docker" / "navidrome" / "playlists"))
LIKED_DIR = MUSIC_DIR / "Liked_Songs"

STATE_FILE = BASE_DIR / "ipod_db_map.json"
HISTORY_FILE = BASE_DIR / "downloaded_history.txt"
SONG_LIST_FILE = BASE_DIR / "downloaded_songs_list.txt"
PLAY_COUNTS_FILE = BASE_DIR / "daily_play_counts.json"
LAST_PLAYBACK_LOG = BASE_DIR / "last_playback.log"
COOKIES_FILE = BASE_DIR / "cookies.txt"
CACHE_FILE = BASE_DIR / ".cache"
DENO_PATH = os.getenv("DENO_PATH", str(HOME / ".deno" / "bin" / "deno"))

CLIENT_NAME = os.getenv("PIPELINE_NAME", "ipod-music-pipeline")
USER_AGENT = f"{CLIENT_NAME}/1.0"

def _parse_playlists(raw: str) -> dict[str, str]:
    playlists = {}
    for entry in raw.split(","):
        if ":" in entry:
            name, pid = entry.split(":", 1)
            if name.strip() and pid.strip():
                playlists[name.strip()] = pid.strip()
    return playlists

PERMANENT_PLAYLISTS = _parse_playlists(os.getenv("SPOTIFY_PERMANENT_PLAYLISTS", ""))

SOURCES = [
    ("MyMusic", MUSIC_DIR),
    ("LocalMusic", LOCAL_MUSIC_DIR),
    ("Daily_Rotation", DAILY_DIR),
]

TEMP_ROTATION_DIRS = {DAILY_DIR}
