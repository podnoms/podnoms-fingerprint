"""Asks Shazam what's playing at a point in a file, through ShazamIO.

ShazamIO isn't an official API: it makes the requests the Shazam app makes,
which Shazam's terms don't allow and which it can change or block at any
time. It's here as a check for a mix's owner, not something to build on.
"""
import asyncio
import os
import subprocess
import tempfile

from aiohttp_retry import ExponentialRetry
from shazamio import Shazam
from shazamio.client import HTTPClient
from shazamio.exceptions import RateLimited

FFMPEG = os.environ.get("FFMPEG_PATH", "ffmpeg")
# ShazamIO fingerprints 12 s, as the app does.
CLIP_SECONDS = 12
# Where to listen, from the point asked about, until something matches: one
# window can land on a blend, a breakdown or bare drums.
OFFSETS = (0, 10, 20)
# Shazam sometimes sits on a request.
REQUEST_TIMEOUT = 20


class Busy(Exception):
    """Shazam is rate limiting us. ShazamIO would retry for minutes, and each
    retry keeps the limit on, so it's turned off and this is said instead."""


def clip(path: str, start: float, seconds: float = CLIP_SECONDS) -> bytes:
    """`seconds` of the file from `start`, as mono 16 kHz WAV. Written to a
    file rather than a pipe, as a WAV's header can only be finished in a file."""
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "clip.wav")
        subprocess.run(
            [FFMPEG, "-v", "error", "-ss", str(start), "-t", str(seconds), "-i", path, "-ac", "1", "-ar", "16000", out],
            capture_output=True, timeout=60, check=True,
        )
        with open(out, "rb") as f:
            return f.read()


def details(track):
    images = track.get("images") or {}
    label = next(
        (item.get("text") for section in track.get("sections") or [] for item in section.get("metadata") or [] if item.get("title") == "Label"),
        None,
    )
    return {
        "title": track.get("title"),
        "artist": track.get("subtitle"),
        "label": label,
        "coverArt": images.get("coverarthq") or images.get("coverart"),
        "url": track.get("url"),
    }


async def listen(path: str, start: float):
    """The first window's match, or None; and what each window heard."""
    shazam = Shazam(http_client=HTTPClient(ExponentialRetry(attempts=1)))
    heard = []
    try:
        for offset in OFFSETS:
            at = start + offset
            try:
                result = await asyncio.wait_for(shazam.recognize(clip(path, at)), REQUEST_TIMEOUT)
            except RateLimited as error:
                raise Busy() from error
            except asyncio.TimeoutError:
                heard.append((offset, "timeout"))
                continue
            track = result.get("track")
            heard.append((offset, track and f"{track.get('subtitle')} – {track.get('title')}"))
            if track:
                return details(track), heard
        return None, heard
    finally:
        await shazam.http_client.close()


def recognise(path: str, start: float):
    """What's playing around `start`, or None, and what each window heard."""
    return asyncio.run(listen(path, start))
