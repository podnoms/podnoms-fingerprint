"""Clips: the stretch of an episode a tracklist says a track plays in, cut
from the episode's audio and fingerprinted here, so the track is recognised
in other mixes. For tracks named by hand where nothing in the index matched.

A clip leaves off EDGE_SECONDS at each end, where the track is likely mixed
with the ones either side, and is at most MAX_SECONDS long. It's only part of
the track, at the mix's tempo; Panako copes with the tempo, but a mix playing
another part of the track won't match it.

Its ID comes from the episode's file and the times, so adding the same clip
again (with its tags changed, say) replaces it rather than adding another.
"""
import hashlib
import os
import shutil
import subprocess
import tempfile

import catalog
import panako
import prints

FFMPEG = os.environ.get("FFMPEG_PATH", "ffmpeg")
EDGE_SECONDS = 20
MIN_SECONDS = 30
MAX_SECONDS = 15 * 60


def clip_id(relative: str, start: float, end: float) -> int:
    digest = hashlib.sha256(f"clip:{relative}:{start:g}:{end:g}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % prints.MAX_ID + 1


def add(path: str, relative: str, start: float, end: float, artist: str | None, title: str,
        name: str, library_id: int | None):
    """Prints the clip and adds it to the library (a new one called `name`
    without `library_id`). Returns (library ID, track ID)."""
    begin = start + EDGE_SECONDS
    length = min(end - EDGE_SECONDS - begin, MAX_SECONDS)
    if length < MIN_SECONDS:
        raise prints.PrintsError(f"Too short: a track needs {MIN_SECONDS + 2 * EDGE_SECONDS} seconds or more")
    track_id = clip_id(relative, start, end)
    if catalog.in_other_library(track_id, library_id):
        raise prints.PrintsError("That clip's ID is another track's")
    os.makedirs(prints.PRINTS_DIR, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".clip-", dir=prints.PRINTS_DIR)
    try:
        # Named by its ID, which Panako then gives its prints.
        audio = os.path.join(staging, f"{track_id}.wav")
        subprocess.run(
            [FFMPEG, "-v", "error", "-ss", f"{begin:.3f}", "-t", f"{length:.3f}", "-i", path, "-ac", "1", "-ar", "16000", audio],
            capture_output=True, timeout=120, check=True,
        )
        for _ in panako.store([audio], staging, 600, PANAKO_STORAGE="FILE", PANAKO_CACHE_FOLDER=staging):
            pass
        printed = os.path.join(staging, f"{track_id}.tdb")
        if not os.path.exists(printed) or os.path.getsize(printed) == 0:
            raise prints.PrintsError("Nothing could be fingerprinted there")
        track = {"id": track_id, "artist": artist, "title": title, "label": None, "duration": round(length, 1)}
        return prints.keep(staging, [track], name, library_id), track_id
    finally:
        shutil.rmtree(staging, ignore_errors=True)
