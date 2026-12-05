#!/usr/bin/env python3
import os
import sys
import json
import time
import struct
import shutil
import random
import requests
from pathlib import Path
from mutagen.mp3 import MP3
from config import (
    CLIENT_NAME,
    DAILY_DIR,
    HISTORY_FILE,
    LAST_PLAYBACK_LOG,
    LIKED_DIR,
    PLAY_COUNTS_FILE,
    SOURCES,
    STATE_FILE,
    TEMP_ROTATION_DIRS,
    USER_AGENT,
)
from generate_playlists import build_m3u_files

LB_USER = os.getenv("LISTENBRAINZ_USERNAME", "").strip()
LB_TOKEN = os.getenv("LISTENBRAINZ_TOKEN", "").strip()
LB_API = "https://api.listenbrainz.org/1"
DAILY_PLAY_THRESHOLD = int(os.getenv("DAILY_PROMOTE_PLAYS", "3"))

def get_promote_threshold(mp3_path: Path) -> int:
    return DAILY_PLAY_THRESHOLD
MAC_EPOCH_OFFSET = 2082844800

def _headers():
    return {"Authorization": f"Token {LB_TOKEN}", "Content-Type": "application/json"}

def _read_mp3_tags(mp3_path):
    try:
        audio = MP3(mp3_path)
        title = str(audio.tags["TIT2"].text[0]) if audio.tags and "TIT2" in audio.tags else mp3_path.stem
        artist = str(audio.tags["TPE1"].text[0]) if audio.tags and "TPE1" in audio.tags else "Unknown Artist"
        album = str(audio.tags["TALB"].text[0]) if audio.tags and "TALB" in audio.tags else ""
        duration_ms = int((audio.info.length or 0) * 1000)
        return artist, title, album, duration_ms
    except Exception:
        return None, None, None, 0

def _record_promoted_song(artist_title, mp3_filename):
    LIKED_DIR.mkdir(parents=True, exist_ok=True)
    existing_songs = set()
    if SONG_LIST_FILE.exists():
        existing_songs = set(SONG_LIST_FILE.read_text(encoding="utf-8").splitlines())
    if artist_title not in existing_songs:
        with open(SONG_LIST_FILE, "a", encoding="utf-8") as f:
            f.write(f"{artist_title}\n")

    hist_key = f"promoted:{mp3_filename}"
    existing_hist = set()
    if HISTORY_FILE.exists():
        existing_hist = set(HISTORY_FILE.read_text(encoding="utf-8").splitlines())
    if hist_key not in existing_hist:
        with open(HISTORY_FILE, "a", encoding="utf-8") as f:
            f.write(f"{hist_key}\n")

def promote_daily_track(src_mp3, artist, title, threshold=DAILY_PLAY_THRESHOLD, dest_filename=None, dest_dir=None):
    target_dir = dest_dir or LIKED_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = dest_filename or src_mp3.name
    dest_mp3 = target_dir / filename
    if not dest_mp3.exists():
        shutil.copy2(src_mp3, dest_mp3)
    _record_promoted_song(f"{artist} - {title}", filename)
    print(f"[Auto-Promote] '{artist} - {title}' reached {threshold} plays -> saved to {target_dir.name}!")

def _load_play_counts():
    if PLAY_COUNTS_FILE.exists():
        try:
            return json.loads(PLAY_COUNTS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def _save_play_counts(play_counts):
    active_rotating = set()
    for d in TEMP_ROTATION_DIRS:
        if d.exists():
            active_rotating.update(f.name for f in d.glob("*.mp3"))
    if active_rotating:
        play_counts = {k: v for k, v in play_counts.items() if k in active_rotating or v >= DAILY_PLAY_THRESHOLD}
    PLAY_COUNTS_FILE.write_text(json.dumps(play_counts, indent=2), encoding="utf-8")

def _submit_listens_batch(listens):
    if not listens:
        return True
    if not LB_TOKEN:
        print("[ListenBrainz] Skipping remote scrobble: LISTENBRAINZ_TOKEN not set in .env")
        return True
    submitted = 0
    for i in range(0, len(listens), 100):
        batch = listens[i:i + 100]
        payload = {"listen_type": "import", "payload": batch}
        try:
            resp = requests.post(f"{LB_API}/submit-listens", headers=_headers(), json=payload, timeout=15)
            if resp.status_code == 200:
                submitted += len(batch)
            else:
                print(f"[ListenBrainz] Submit error ({resp.status_code}): {resp.text[:200]}")
                return False
        except Exception as e:
            print(f"[ListenBrainz] Network error submitting listens: {e}")
            return False
    print(f"[ListenBrainz] Successfully submitted {submitted} listens!")
    return True

def _ordered_source_paths(expected_count=None):
    if expected_count is not None and STATE_FILE.exists():
        try:
            db_map = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if len(db_map) == expected_count:
                # Reconstruct exact previous sync order by grouping ipod_db_map keys under SOURCES
                map_paths = {Path(k) for k in db_map.keys()}
                ordered_prev = []
                seen_prev = set()
                for _, base_dir in SOURCES:
                    for mp3 in sorted([p for p in map_paths if str(p).startswith(str(base_dir) + "/")]):
                        if str(mp3) not in seen_prev:
                            seen_prev.add(str(mp3))
                            ordered_prev.append(mp3)
                if len(ordered_prev) == expected_count:
                    return ordered_prev
        except Exception:
            pass

    ordered = []
    seen = set()
    for _, base_dir in SOURCES:
        if not base_dir.is_dir():
            continue
        for mp3 in sorted(base_dir.rglob("*.mp3")):
            if mp3.is_file():
                s = str(mp3)
                if s not in seen:
                    seen.add(s)
                    ordered.append(mp3)
    return ordered

def scrobble_apple_play_counts(mountpoint_str, play_counts):
    mount = Path(mountpoint_str)
    pc_path = mount / "iPod_Control" / "iTunes" / "Play Counts"
    if not pc_path.exists():
        return False

    raw = pc_path.read_bytes()
    if len(raw) < 16 or raw[:4] != b"mhdp":
        print("[ListenBrainz] Unrecognized Apple Play Counts header; skipping.")
        return False

    hdr_len, entry_len, entry_count = struct.unpack_from("<III", raw, 4)
    ordered_tracks = _ordered_source_paths(expected_count=entry_count)
    if entry_count != len(ordered_tracks):
        print(f"[ListenBrainz] Apple Play Counts entry mismatch ({entry_count} vs {len(ordered_tracks)}); clearing stale file.")
        pc_path.unlink(missing_ok=True)
        return False

    listens = []
    promoted_any = False
    now_unix = int(time.time())

    for idx in range(entry_count):
        off = hdr_len + (idx * entry_len)
        if off + 12 > len(raw):
            break
        plays, last_played_mac, _ = struct.unpack_from("<III", raw, off)
        if plays <= 0:
            continue

        src_mp3 = ordered_tracks[idx]
        if not src_mp3.exists():
            continue

        artist, title, album, dur_ms = _read_mp3_tags(src_mp3)
        if not artist or not title or artist == "Unknown Artist":
            continue

        if src_mp3.parent in TEMP_ROTATION_DIRS:
            track_key = src_mp3.name
            thresh = get_promote_threshold(src_mp3)
            play_counts[track_key] = play_counts.get(track_key, 0) + plays
            if play_counts[track_key] >= thresh:
                promote_daily_track(src_mp3, artist, title, threshold=thresh)
                promoted_any = True

        base_ts = (last_played_mac - MAC_EPOCH_OFFSET) if last_played_mac > MAC_EPOCH_OFFSET else now_unix
        for p in range(plays):
            ts = max(1, base_ts - (p * max(60, dur_ms // 1000)))
            meta = {
                "artist_name": artist,
                "track_name": title,
                "additional_info": {
                    "submission_client": f"{CLIENT_NAME}-appleos",
                    "duration_ms": dur_ms,
                },
            }
            if album:
                meta["release_name"] = album
            listens.append({"listened_at": ts, "track_metadata": meta})

    if listens:
        print(f"[ListenBrainz] Found {len(listens)} completed plays from Stock Apple OS.")
        if _submit_listens_batch(listens):
            pc_path.unlink(missing_ok=True)
    else:
        pc_path.unlink(missing_ok=True)

    return promoted_any

def scrobble_rockbox_log(mountpoint_str, play_counts):
    mount = Path(mountpoint_str)
    log_path = mount / ".rockbox" / "playback.log"
    if not log_path.exists():
        alt_log = mount / "playback.log"
        if alt_log.exists():
            log_path = alt_log
        else:
            print("[ListenBrainz] No Rockbox playback.log found on iPod.")
            return False

    raw_text = log_path.read_text(encoding="utf-8", errors="ignore")
    LAST_PLAYBACK_LOG.write_text(raw_text, encoding="utf-8")

    def _norm_rel(path_str):
        s = path_str.strip().lstrip("/")
        if s.startswith("<HDD0>/"):
            s = s[len("<HDD0>/"):]
        return s.lstrip("/").lower()

    rev_map = {}
    if STATE_FILE.exists():
        try:
            db_map = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            for src_path, info in db_map.items():
                rel = info.get("relpath", "")
                if rel:
                    rev_map[_norm_rel(rel)] = Path(src_path)
        except Exception:
            pass

    listens = []
    promoted_any = False

    for line in raw_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":", 4)
        if len(parts) == 5:
            ts_str, elapsed_str, total_str, status, track_rel = parts
            if status != "L":
                continue
        elif len(parts) == 4:
            ts_str, elapsed_str, total_str, track_rel = parts
            try:
                elapsed_ms = int(elapsed_str)
                total_ms = int(total_str)
            except ValueError:
                continue
            if total_ms <= 0 or not (elapsed_ms >= total_ms - 2000 or (elapsed_ms / total_ms) >= 0.90):
                continue
        else:
            continue

        try:
            listened_at = int(ts_str)
        except ValueError:
            continue

        clean_rel = track_rel.strip().lstrip("/")
        if clean_rel.startswith("<HDD0>/"):
            clean_rel = clean_rel[len("<HDD0>/"):]
        clean_rel = clean_rel.lstrip("/")

        local_src = rev_map.get(_norm_rel(clean_rel))
        target_mp3 = local_src if (local_src and local_src.exists()) else (mount / clean_rel)
        if not target_mp3.exists():
            print(f"[ListenBrainz] Skipping missing file for log entry: {clean_rel}")
            continue

        artist, title, album, dur_ms = _read_mp3_tags(target_mp3)
        if not artist or not title or artist == "Unknown Artist":
            continue

        if local_src and local_src.parent in TEMP_ROTATION_DIRS:
            track_key = local_src.name
            thresh = get_promote_threshold(local_src)
            dest_dir = LIKED_DIR
            play_counts[track_key] = play_counts.get(track_key, 0) + 1
            if play_counts[track_key] >= thresh:
                promote_daily_track(target_mp3, artist, title, threshold=thresh, dest_filename=local_src.name, dest_dir=dest_dir)
                promoted_any = True

        meta = {
            "artist_name": artist,
            "track_name": title,
            "additional_info": {
                "submission_client": f"{CLIENT_NAME}-rockbox",
                "duration_ms": dur_ms,
            },
        }
        if album:
            meta["release_name"] = album

        listens.append({"listened_at": listened_at, "track_metadata": meta})

    if listens:
        print(f"[ListenBrainz] Found {len(listens)} completed plays from Rockbox.")
        if _submit_listens_batch(listens):
            log_path.unlink(missing_ok=True)
    else:
        print("[ListenBrainz] No completed listens in Rockbox log.")
        log_path.unlink(missing_ok=True)

    return promoted_any


def scrobble_ipod_logs(mountpoint_str):
    play_counts = _load_play_counts()
    promoted_rb = scrobble_rockbox_log(mountpoint_str, play_counts)
    promoted_ap = scrobble_apple_play_counts(mountpoint_str, play_counts)
    _save_play_counts(play_counts)
    if promoted_rb or promoted_ap:
        build_m3u_files()

def fetch_listenbrainz_recommendations(limit=50):
    if not LB_USER:
        print("[ListenBrainz] LISTENBRAINZ_USERNAME not set in .env")
        return []

    known_history = set()
    if HISTORY_FILE.exists():
        known_history = set(HISTORY_FILE.read_text(encoding="utf-8").splitlines())

    candidates = []
    seen_keys = set()
    skip_tags = ("(instrumental)", "(a cappella)", "(acapella)", "(amended", "(clean version)", "(radio edit)")

    def add_candidate(artist, title, album="ListenBrainz Discovery"):
        if not artist or not title:
            return
        if any(tag in title.lower() for tag in skip_tags):
            return
        key = f"{artist.lower().strip()} - {title.lower().strip()}"
        if key in seen_keys or f"lb:{key}" in known_history:
            return
        seen_keys.add(key)
        candidates.append({
            "name": title.strip(),
            "artists": [{"name": artist.strip()}],
            "album": {"name": album, "release_date": "", "images": []},
            "track_number": 1,
        })

    try:
        r = requests.get(f"{LB_API}/user/{LB_USER}/playlists/createdfor", headers=_headers(), timeout=15)
        if r.status_code == 200:
            for pl_wrap in r.json().get("playlists", []):
                pl_id = pl_wrap.get("playlist", {}).get("identifier", "").split("/")[-1]
                if not pl_id:
                    continue
                pr = requests.get(f"{LB_API}/playlist/{pl_id}", headers=_headers(), timeout=15)
                if pr.status_code == 200:
                    for tr in pr.json().get("playlist", {}).get("track", []):
                        add_candidate(tr.get("creator"), tr.get("title"), tr.get("album") or "ListenBrainz Exploration")
    except Exception as e:
        print(f"[ListenBrainz] Playlist fetch warning: {e}")

    seed_artists = []
    try:
        lr = requests.get(f"{LB_API}/user/{LB_USER}/listens?count=25", headers=_headers(), timeout=15)
        if lr.status_code == 200:
            for item in lr.json().get("payload", {}).get("listens", []):
                a = item.get("track_metadata", {}).get("artist_name")
                if a and a not in seed_artists:
                    seed_artists.append(a)
    except Exception:
        pass

    if not seed_artists:
        seed_artists = [a.strip() for a in os.getenv("DISCOVERY_FALLBACK_ARTISTS", "Daft Punk,Linkin Park,Tiesto,Coldplay,Gorillaz").split(",") if a.strip()]

    random.shuffle(seed_artists)
    for artist_name in seed_artists[:5]:
        if len(candidates) >= limit * 2:
            break
        try:
            mb = requests.get(
                "https://musicbrainz.org/ws/2/artist/",
                params={"query": f'artist:"{artist_name}"', "fmt": "json", "limit": 1},
                headers={"User-Agent": USER_AGENT},
                timeout=10,
            )
            artists_res = mb.json().get("artists", []) if mb.status_code == 200 else []
            if not artists_res:
                continue
            mbid = artists_res[0]["id"]
            radio = requests.get(
                f"{LB_API}/explore/lb-radio",
                params={"prompt": f"artist:({mbid})", "mode": "easy"},
                headers=_headers(),
                timeout=15,
            )
            if radio.status_code == 200:
                payload = radio.json().get("payload", {}).get("jspf", {}).get("playlist", {})
                for tr in payload.get("track", []):
                    add_candidate(tr.get("creator"), tr.get("title"), tr.get("album") or "ListenBrainz Radio")
        except Exception:
            continue

    random.shuffle(candidates)
    return candidates[:limit]

if __name__ == "__main__":
    if len(sys.argv) == 2:
        scrobble_ipod_logs(sys.argv[1])
    else:
        recs = fetch_listenbrainz_recommendations(limit=10)
        for r in recs:
            print(f"{r['artists'][0]['name']} - {r['name']}")
