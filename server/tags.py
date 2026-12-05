"""A track's artist, title and label, from its tags or failing that its name."""
import json
import os
import subprocess

FFPROBE = os.environ.get("FFPROBE_PATH", "ffprobe")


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
        return found.get("artist") or None, found["title"], found.get("publisher") or found.get("label") or None
    name = os.path.splitext(os.path.basename(path))[0].replace("_", " ")
    artist, sep, title = name.partition(" - ")
    return (artist.strip(), title.strip(), None) if sep and title.strip() else (None, name.strip(), None)
