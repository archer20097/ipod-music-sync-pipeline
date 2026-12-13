#!/usr/bin/env python3

import json
import subprocess
from datetime import datetime
from pathlib import Path
from datetime import datetime
import listenbrainz_sync

_JXA = """
const t = Application('Music').libraryPlaylists[0].tracks;
const ids = t.persistentID(), n = t.name(), a = t.artist(), al = t.album(),
      pc = t.playedCount(), pd = t.playedDate(), d = t.duration();
JSON.stringify(ids.map((id, i) => ({
  id, title: n[i], artist: a[i], album: al[i],
  count: pc[i], date: pd[i], dur: d[i]
})));
"""

MIN_VALID_TS = 1033430400   # ListenBrainz rejects listens from before ~2002
MAX_LISTEN_BYTES = 10240

def _size(obj):
    return len(json.dumps(obj, ensure_ascii=False).encode("utf-8"))

def _to_unix(naive_dt):
    """iPod timestamps have no time zone, so treat them as this Mac's local time."""
    return int(naive_dt.astimezone().timestamp())

def build_listens(tracks, since=None, expand_plays=False):
    """Convert track dicts into a flat, time-sorted list of ListenBrainz listens."""
    now = int(datetime.now().timestamp())
    listens = []

    for t in tracks:
        if t["plays_new"] < 1 or not t["last_played"] or not t["artist"] or not t["title"]:
            continue

        last_ts = _to_unix(t["last_played"])
        if last_ts < MIN_VALID_TS or last_ts > now:
            continue

        info = {"media_player": "iPod Video", "submission_client": "ipod-playcount-script"}
        if t["length_ms"]:
            info["duration_ms"] = t["length_ms"]

        meta = {"artist_name": t["artist"], "track_name": t["title"],
                "additional_info": info}
        if t["album"]:
            meta["release_name"] = t["album"]

        n = t["plays_new"] if expand_plays else 1
        step = max((t["length_ms"] or 180_000) // 1000, 1)
        for k in range(n):
            ts = last_ts - k * step
            if since is None or ts > since:
                listens.append({"listened_at": ts, "track_metadata": meta})

    return sorted(listens, key=lambda l: l["listened_at"])


def sanitize_listens(listens, verbose=True):
    keep, dropped = [], 0
    for l in listens:
        m = l["track_metadata"]
        for k in ("artist_name", "track_name", "release_name"):
            if m.get(k):
                m[k] = m[k][:500]
        if _size(l) > MAX_LISTEN_BYTES:
            dropped += 1
            if verbose:
                print("Dropped oversize listen:", m.get("artist_name"), "-", m.get("track_name"))
            continue
        keep.append(l)
    if verbose and keep:
        print(f"{len(keep)} listens, largest {max(_size(l) for l in keep)} bytes, {dropped} dropped")
    return keep

def read_music_library():
    """Return every library track with its play count and last played date."""
    out = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", _JXA],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def tracks_with_new_plays(snapshot_path="./music_listens_snapshot.json", first_run="baseline"):
    """
    Compare the library to the last saved snapshot.
    Returns (tracks, commit). Tracks use the same keys as read_ipod_playcounts(),
    so build_listenbrainz_payloads() accepts them. Call commit() only after a
    successful submit, so a failed upload gets retried next time.
    """
    path = Path(snapshot_path)#.expanduser()
    old = json.loads(path.read_text()) if path.exists() else None
    lib = read_music_library()

    def commit():
        path.write_text(json.dumps({t["id"]: t["count"] or 0 for t in lib}))

    if old is None:          # first run: just record a baseline, submit nothing
        if first_run == "baseline":
            return [], commit
        old = {}

    tracks = []
    for t in lib:
        new = (t["count"] or 0) - old.get(t["id"], 0)
        if new < 1 or not t["date"]:
            continue
        # JXA gives UTC ISO strings; convert to naive local time to match the iPod code
        last = (datetime.fromisoformat(t["date"].replace("Z", "+00:00"))
                .astimezone().replace(tzinfo=None))
        tracks.append({
            "title": t["title"], "artist": t["artist"], "album": t["album"],
            "length_ms": int((t["dur"] or 0) * 1000),
            "plays_new": new, "last_played": last,
        })
    return tracks, commit


def submit_music_library_listens(expand_plays=False, first_run="baseline", limit=None):
    tracks, commit = tracks_with_new_plays(first_run=first_run)
    listens = sanitize_listens(build_listens(tracks, expand_plays=expand_plays))

    if limit:
        listens = listens[-limit:]

    if not listenbrainz_sync.submit_listens_batch(listens):
        print("Submit failed, snapshot not saved, so nothing is lost")
        return 0

    if not limit:
        commit()
    return len(listens)

if __name__ == "__main__":
    import sys
    args = sys.argv[1:]

    if args[:1] == ["first"]:                    # initial import
        limit = int(args[1]) if len(args) > 1 else None
        n = submit_music_library_listens(first_run="import", limit=limit)
    else:                                          # regular runs after that
        n = submit_music_library_listens()
    print(f"Submitted {n} listens")