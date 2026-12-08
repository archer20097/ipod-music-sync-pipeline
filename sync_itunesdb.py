#!/usr/bin/env python3
import os
import sys
import json
import time
import random
import shutil
import string
import struct
from pathlib import Path
import mutagen
from config import SOURCES, STATE_FILE, OWNERS_NAME
MAC_EPOCH_OFFSET = 2082844800

supported_formats = [".mp3", ".m4a", ".flac", ".aac"]

def mac_timestamp(unix_ts=None):
    return int((unix_ts or time.time()) + MAC_EPOCH_OFFSET)

def make_mhod_string(mhod_type, text):
    if not text:
        text = ""
    encoded = text.encode("utf-16-le")
    total_len = 40 + len(encoded)
    header = struct.pack("<4sIII I I", b"mhod", 24, total_len, mhod_type, 0, 0)
    subhdr = struct.pack("<IIII", 1, len(encoded), 1, 0)
    return header + subhdr + encoded

def make_mhod_playlist_index(index):
    header = struct.pack("<4sIII I I", b"mhod", 24, 44, 100, 0, 0)
    payload = struct.pack("<I16s", index, b"\x00" * 16)
    return header + payload

def build_mhit(track):
    mhods = [
        make_mhod_string(1, track["title"]),
        make_mhod_string(2, track["ipod_path"]),
        make_mhod_string(3, track["album"]),
        make_mhod_string(4, track["artist"]),
        make_mhod_string(5, "MPEG audio file"),
    ]
    mhod_blob = b"".join(mhods)
    hdr_len = 244
    total_len = hdr_len + len(mhod_blob)

    hdr = bytearray(hdr_len)
    struct.pack_into("<4sIII", hdr, 0, b"mhit", hdr_len, total_len, len(mhods))
    struct.pack_into("<IIII", hdr, 16, track["id"], 1, 0, 0x4D503320)
    ts = mac_timestamp(track["mtime"])
    struct.pack_into("<III", hdr, 32, ts, track["size"], track["duration_ms"])
    struct.pack_into("<IIII", hdr, 44, track["track_num"], 0, track["year"], track["bitrate"])
    struct.pack_into("<HH", hdr, 60, track["sample_rate"], 0)
    struct.pack_into("<IIII", hdr, 104, ts, 0, 0, ts)
    struct.pack_into("<Q", hdr, 128, track["dbid"])
    return bytes(hdr) + mhod_blob

def build_mhyp(name, track_ids, is_master=False):
    mhod_title = make_mhod_string(1, name)
    mhips = []
    for idx, tid in enumerate(track_ids):
        mhod_pos = make_mhod_playlist_index(idx)
        mhip_hdr_len = 76
        mhip_total = mhip_hdr_len + len(mhod_pos)
        mhip = bytearray(mhip_hdr_len)
        struct.pack_into("<4sIII", mhip, 0, b"mhip", mhip_hdr_len, mhip_total, 1)
        struct.pack_into("<IIII", mhip, 16, 0, 0, tid, mac_timestamp())
        mhips.append(bytes(mhip) + mhod_pos)

    mhip_blob = b"".join(mhips)
    hdr_len = 108
    total_len = hdr_len + len(mhod_title) + len(mhip_blob)
    hdr = bytearray(hdr_len)
    struct.pack_into("<4sIII", hdr, 0, b"mhyp", hdr_len, total_len, 1)
    struct.pack_into("<IIII", hdr, 16, len(mhips), 1 if is_master else 0, 0, mac_timestamp())
    struct.pack_into("<Q", hdr, 32, random.getrandbits(63))
    return bytes(hdr) + mhod_title + mhip_blob

def write_itunes_db(db_path, tracks, playlists):
    mhit_blob = b"".join(build_mhit(t) for t in tracks)
    mhlt = bytearray(92)
    struct.pack_into("<4sII", mhlt, 0, b"mhlt", 92, len(tracks))
    mhsd1_hdr = struct.pack("<4sIII", b"mhsd", 96, 96 + len(mhlt) + len(mhit_blob), 1) + (b"\x00" * 80)
    mhsd1 = mhsd1_hdr + bytes(mhlt) + mhit_blob

    all_ids = [t["id"] for t in tracks]
    mhyp_list = [build_mhyp(str(OWNERS_NAME) + "'s IPOD", all_ids, is_master=True)]
    for pl_name, pl_ids in sorted(playlists.items()):
        if pl_ids:
            mhyp_list.append(build_mhyp(pl_name, pl_ids, is_master=False))
    mhyp_blob = b"".join(mhyp_list)
    mhlp = bytearray(92)
    struct.pack_into("<4sII", mhlp, 0, b"mhlp", 92, len(mhyp_list))
    mhsd2_hdr = struct.pack("<4sIII", b"mhsd", 96, 96 + len(mhlp) + len(mhyp_blob), 2) + (b"\x00" * 80)
    mhsd2 = mhsd2_hdr + bytes(mhlp) + mhyp_blob

    hdr_len = 104
    total_len = hdr_len + len(mhsd1) + len(mhsd2)
    mhbd = bytearray(hdr_len)
    struct.pack_into("<4sIII", mhbd, 0, b"mhbd", hdr_len, total_len, 1)
    struct.pack_into("<IIQ", mhbd, 16, 0x19, 2, random.getrandbits(63))
    struct.pack_into("<H", mhbd, 32, 2)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with open(db_path, "wb") as f:
        f.write(bytes(mhbd) + mhsd1 + mhsd2)

def alloc_ipod_relpath(ipod_root, used_relpaths, src_path):
    chars = string.ascii_uppercase
    while True:
        folder = f"F{random.randint(0, 49):02d}"
        fname = "".join(random.choices(chars, k=4)) + src_path.suffix
        rel = f"iPod_Control/Music/{folder}/{fname}"
        if rel not in used_relpaths and not (ipod_root / rel).exists():
            used_relpaths.add(rel)
            return rel

def read_mp3_meta(path):
    title = path.stem
    artist = "Unknown Artist"
    album = "Unknown Album"
    track_num = 0
    year = 0
    duration_ms = 0
    bitrate = 320
    sample_rate = 44100

    try:
        audio = mutagen.File(path)
        if audio is None:
           print("Audio format not supported!") 
           sys.exit(1)
        duration_ms = int((audio.info.length or 0) * 1000)
        bitrate = int((audio.info.bitrate or 320000) / 1000)
        sample_rate = int(audio.info.sample_rate or 44100)
        if audio.tags:
            if "TIT2" in audio.tags: title = str(audio.tags["TIT2"].text[0])
            if "TPE1" in audio.tags: artist = str(audio.tags["TPE1"].text[0])
            if "TALB" in audio.tags: album = str(audio.tags["TALB"].text[0])
            if "TRCK" in audio.tags:
                raw_tr = str(audio.tags["TRCK"].text[0]).split("/")[0]
                if raw_tr.isdigit(): track_num = int(raw_tr)
            if "TDRC" in audio.tags:
                raw_yr = str(audio.tags["TDRC"].text[0])[:4]
                if raw_yr.isdigit(): year = int(raw_yr)
    except Exception:
        pass

    return {
        "title": title,
        "artist": artist,
        "album": album,
        "track_num": track_num,
        "year": year,
        "duration_ms": duration_ms,
        "bitrate": bitrate,
        "sample_rate": sample_rate,
    }

def sync_to_ipod(mountpoint_str):
    ipod_root = Path(mountpoint_str)
    if not ipod_root.is_dir():
        print(f"Mountpoint not found: {ipod_root}")
        sys.exit(1)

    state = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    desired_files = {}  # src_str -> list of (apple_pl, rockbox_m3u_relpath)
    for lib_name, base_dir in SOURCES:
        if not base_dir.is_dir():
            continue
        files = [p for p in base_dir.rglob("*") if p.is_file() and p.suffix.lower() in supported_formats]
        for mp3 in sorted(files):
            if not mp3.is_file():
                continue
            src_str = str(mp3)
            desired_files.setdefault(src_str, [])
            if lib_name in ("Daily_Rotation",):
                desired_files[src_str].append((lib_name, f"{lib_name}.m3u"))
            elif lib_name == "LocalMusic":
                sub = mp3.parent.name if mp3.parent != base_dir else "General"
                # Apple OS gets one clean "Classic_iPod" playlist; Rockbox puts artists inside Playlists/Classic_iPod/
                desired_files[src_str].append(("Classic_iPod", "Classic_iPod.m3u"))
            else:
                pl = mp3.parent.name if mp3.parent != base_dir else "MyMusic"
                desired_files[src_str].append((pl, f"{pl}.m3u"))

    removed = 0
    for old_src in list(state.keys()):
        if old_src not in desired_files:
            old_rel = state[old_src]["relpath"]
            old_dest = ipod_root / old_rel
            if old_dest.exists():
                old_dest.unlink()
            del state[old_src]
            removed += 1

    used_relpaths = {entry["relpath"] for entry in state.values()}
    tracks = []
    apple_playlists = {}
    rockbox_playlists = {}
    copied = 0
    next_id = 100

    for src_str, assignments in desired_files.items():
        src_path = Path(src_str)
        st = src_path.stat()
        entry = state.get(src_str)

        if not entry or not (ipod_root / entry["relpath"]).exists():
            relpath = entry["relpath"] if entry else alloc_ipod_relpath(ipod_root, used_relpaths, src_path)
            dest_path = ipod_root / relpath
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dest_path)
            print(f"[COPY] {src_path.name} -> {relpath}")
            entry = {"relpath": relpath, "size": st.st_size, "mtime": int(st.st_mtime)}
            state[src_str] = entry
            copied += 1
        elif entry.get("size") != st.st_size or entry.get("mtime") != int(st.st_mtime):
            dest_path = ipod_root / entry["relpath"]
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dest_path)
            print(f"[COPY] {src_path.name} -> {entry['relpath']}")
            entry["size"] = st.st_size
            entry["mtime"] = int(st.st_mtime)
            copied += 1

        meta = read_mp3_meta(src_path)
        tid = next_id
        next_id += 1
        ipod_colon_path = ":" + entry["relpath"].replace("/", ":")

        tracks.append({
            "id": tid,
            "dbid": random.getrandbits(63),
            "ipod_path": ipod_colon_path,
            "relpath": entry["relpath"],
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            **meta,
        })

        src_path = Path(src_str)
        raw_artist = (meta.get("artist") or "").replace("\n", " ").strip()
        raw_title = (meta.get("title") or "").replace("\n", " ").strip()
        if not raw_artist or raw_artist == "Unknown Artist":
            parts = src_path.parts
            if "LocalMusic" in parts:
                idx = parts.index("LocalMusic")
                if idx + 1 < len(parts) - 1:
                    raw_artist = parts[idx + 1]
        artist = raw_artist or "Unknown Artist"
        title = raw_title or src_path.stem
        dur_sec = max(0, int(meta.get("duration_ms", 0)) // 1000)
        extinf_line = f"#EXTINF:{dur_sec},{artist} - {title}"

        for apple_pl, rb_m3u_rel in assignments:
            apple_playlists.setdefault(apple_pl, []).append(tid)
            rockbox_playlists.setdefault(rb_m3u_rel, []).append((extinf_line, entry["relpath"]))

    # 1. Write Apple iTunesDB (clean top-level playlists only)
    write_itunes_db(ipod_root / "iPod_Control/iTunes/iTunesDB", tracks, apple_playlists)

    # 2. Rebuild /Playlists cleanly with Classic_iPod/* tucked into a subfolder
    rb_pl_dir = ipod_root / "Playlists"
    if rb_pl_dir.exists():
        shutil.rmtree(rb_pl_dir)
    rb_pl_dir.mkdir(parents=True, exist_ok=True)

    for rb_m3u_rel, items in rockbox_playlists.items():
        m3u_file = rb_pl_dir / rb_m3u_rel
        m3u_file.parent.mkdir(parents=True, exist_ok=True)
        # Adjust relative depth (../ for top-level, ../../ for Classic_iPod/ subfolder)
        depth_prefix = "../../" if "/" in rb_m3u_rel else "../"
        with open(m3u_file, "w", encoding="utf-8") as f:
            f.write("#EXTM3U\n")
            for extinf, rel in items:
                f.write(f"{extinf}\n{depth_prefix}{rel}\n")

    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"Dual-OS iPod Sync complete: {len(tracks)} total tracks ({copied} copied, {removed} removed), {len(apple_playlists)} Apple playlists, {len(rockbox_playlists)} Rockbox playlists.")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: sync_itunesdb.py /mnt/ipod")
        sys.exit(1)
    sync_to_ipod(sys.argv[1])
