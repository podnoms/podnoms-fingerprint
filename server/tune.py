"""What's playing at a point in an episode, by either engine:

- panako: matched against the index (the library's tracks, from audio or
  uploaded prints). Only finds what's in the index, but copes with DJs'
  tempo changes and has no limits.
- shazam: asked of Shazam through ShazamIO (see shazam.py). Knows most
  released music, but is rate limited and unofficial.
"""
import os
import subprocess
import tempfile

import panako
from identify import describe
from shazam import recognise

FFMPEG = os.environ.get("FFMPEG_PATH", "ffmpeg")
# Panako listens to this much around the point: 40 s matched real mixes far
# more surely than 25 s (scores of 80-900 against noise of 6-16).
PANAKO_SECONDS = 40
# Under this, a match is chance.
PANAKO_MIN_SCORE = 30


def panako_at(path: str, start: float):
    """The match around `start`, or None, and what Panako heard (for the log)."""
    with tempfile.TemporaryDirectory() as folder:
        clip = os.path.join(folder, "clip.wav")
        subprocess.run(
            [FFMPEG, "-v", "error", "-ss", str(max(0.0, start - PANAKO_SECONDS / 2)), "-t", str(PANAKO_SECONDS),
             "-i", path, "-ac", "1", "-ar", "16000", clip],
            capture_output=True, timeout=60, check=True,
        )
        matches = panako.query(clip)
    best = matches[0] if matches else None
    heard = best and f"{best['id']} score {best['score']:.0f}"
    if not best or best["score"] < PANAKO_MIN_SCORE:
        return None, heard
    artist, title, label = describe(best)
    return {"title": title, "artist": artist, "label": label, "coverArt": None, "url": None}, heard


def tune_at(engine: str, path: str, start: float):
    """(match or None, what was heard). Raises shazam.Busy while Shazam limits us."""
    if engine == "panako":
        return panako_at(path, start)
    return recognise(path, start)
