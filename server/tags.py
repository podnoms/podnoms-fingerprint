"""A track's artist, title and label, from its tags or failing that its name,
cleaned of what downloads and tag editors leave in them (see clean)."""
import html
import json
import os
import re
import subprocess
import unicodedata
from urllib.parse import unquote

FFPROBE = os.environ.get("FFPROBE_PATH", "ffprobe")


# Characters that start UTF-8 read as Windows-1252 or Latin-1: "NiconÃ©".
MOJIBAKE = re.compile(r"[ÃÂâÅÆÐÑÎÏ][\x80-\xbf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]")
URL_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")
# Entities whose punctuation a filename lost: "Artist_amp_Artist", "we_039_ve".
FLAT_AMP = re.compile(r"(?<=\w)[\s_]+amp[\s_]+(?=\w)")
FLAT_APOSTROPHE = re.compile(r"(?<=\w)[\s_]+#?0?39[\s_;]*(?=(?:s|t|ll|re|ve|d|m)\b)")


def _undo_mojibake(text: str) -> str:
    """Text whose UTF-8 was read as Windows-1252 (or Latin-1), once or more,
    as it was meant; anything that isn't stays as it is."""
    for _ in range(3):
        if not MOJIBAKE.search(text):
            break
        raw = bytearray()
        try:
            for ch in text:
                try:
                    raw += ch.encode("cp1252")
                except UnicodeEncodeError:
                    if ord(ch) > 0xFF:
                        raise
                    raw.append(ord(ch))
            fixed = raw.decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            break
        if fixed == text:
            break
        text = fixed
    return text


def clean(text):
    """A name as it should read: HTML entities ("&amp;", "&#039;", even twice
    over), URL escapes ("%28"), mis-decoded UTF-8 ("TrentemÃ¸ller") and
    entities a filename flattened ("_amp_") undone; invisible characters
    dropped and spaces tidied. None or blank gives None."""
    if not text:
        return None
    if URL_ESCAPE.search(text):
        text = unquote(text)
    for _ in range(3):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = _undo_mojibake(text)
    text = FLAT_AMP.sub(" & ", text)
    text = FLAT_APOSTROPHE.sub("'", text)
    text = unicodedata.normalize("NFC", text)
    # Tabs and line breaks become spaces; zero-width and direction marks go.
    text = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", text).strip() or None


def describe_tags(artist, title, label):
    """(artist, title, label) cleaned, keeping a title."""
    return clean(artist), clean(title) or (title or "").strip() or "Unknown", clean(label)


def tags(path: str):
    """(artist, title, label) for the file at `path`; the title is never empty."""
    try:
        probe = subprocess.run(
            [FFPROBE, "-v", "quiet", "-show_entries", "format_tags", "-of", "json", path],
            capture_output=True, text=True, timeout=30, check=True,
        )
        found = {k.lower(): v.strip() for k, v in json.loads(probe.stdout).get("format", {}).get("tags", {}).items()}
    except (subprocess.SubprocessError, ValueError):
        found = {}
    if found.get("title"):
        return describe_tags(found.get("artist"), found["title"], found.get("publisher") or found.get("label"))
    name = clean(os.path.splitext(os.path.basename(path))[0].replace("_", " ")) or os.path.basename(path)
    return describe_tags(*split_name(name), None)


def split_name(name: str):
    """(artist, title) from a name made from a filename: "Artist - Title", or
    "Artist-Title" when there's only the one hyphen; otherwise all title."""
    artist, sep, title = name.partition(" - ")
    if not sep and name.count("-") == 1:
        artist, sep, title = name.partition("-")
    return (artist, title) if sep and artist.strip() and title.strip() else (None, name)
