#!/usr/bin/env python3
from config import LOCAL_MUSIC_DIR, DAILY_DIR, MUSIC_DIR, NAVIDROME_PLAYLISTS_DIR, PLAYLISTS_DIR

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".flac", ".ogg", ".wav"}

NAVIDROME_SOURCES = [
    (MUSIC_DIR, "/music/MyMusic"),
    (DAILY_DIR, "/music/Daily_Rotation"),
]


def build_navidrome_m3u_files():
    NAVIDROME_PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    expected = set()

    for base_dir, container_prefix in NAVIDROME_SOURCES:
        if not base_dir.exists():
            continue

        if base_dir == MUSIC_DIR:
            for item in sorted(base_dir.iterdir()):
                if not item.is_dir():
                    continue
                files = sorted(f for f in item.rglob("*") if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS)
                if not files:
                    continue
                m3u_name = f"{item.name}.m3u"
                expected.add(m3u_name)
                lines = [f"{container_prefix}/{t.relative_to(base_dir).as_posix()}" for t in files]
                (NAVIDROME_PLAYLISTS_DIR / m3u_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        else:
            files = sorted(f for f in base_dir.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS)
            if not files:
                continue
            m3u_name = f"{base_dir.name}.m3u"
            expected.add(m3u_name)
            lines = [f"{container_prefix}/{t.name}" for t in files]
            (NAVIDROME_PLAYLISTS_DIR / m3u_name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    for old_m3u in NAVIDROME_PLAYLISTS_DIR.glob("*.m3u"):
        if old_m3u.name not in expected:
            old_m3u.unlink()


def build_m3u_files():
    PLAYLISTS_DIR.mkdir(parents=True, exist_ok=True)
    for base_dir in (MUSIC_DIR, LOCAL_MUSIC_DIR):
        if not base_dir.exists():
            continue
        lib_name = base_dir.name
        for item in base_dir.iterdir():
            if not item.is_dir():
                continue
            files = sorted(f for f in item.rglob("*") if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS)
            if not files:
                continue
            lines = [f"../Music/{lib_name}/{t.relative_to(base_dir).as_posix()}" for t in files]
            (PLAYLISTS_DIR / f"{item.name}.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")

    build_navidrome_m3u_files()


if __name__ == "__main__":
    build_m3u_files()
