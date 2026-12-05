"""Identifies the tracks in a mix: runs Panako's monitor over it and turns
the matches into a tracklist (see spike/NOTES.md for where the numbers come
from)."""
import re

import catalog
import panako
from tags import tags

# Matches scoring under this are chance: real ones score 60 and up, noise 6-20.
MIN_SCORE = 40
# A track matched in one chunk only is kept if it scores this much.
STRONG = 80
# A track can drop out for a few minutes while it's blended or filtered.
GAP_SECONDS = 240


def parse(output: str):
    """Monitor's matches, placed in the mix: times are within each chunk, whose
    place in the mix ends its path ("<mix>-60.0_85.0")."""
    for m in panako.parse_results(output):
        chunk = re.search(r"-(\d+(?:\.\d+)?)_(\d+(?:\.\d+)?)$", m["query"])
        offset = float(chunk.group(1)) if chunk else 0.0
        yield {**m, "chunk": offset, "start": offset + m["start"], "stop": offset + m["stop"]}


def describe(match, library_path=lambda file: file):
    """(artist, title, label) for a matched track: from the catalog if it came
    from uploaded prints, otherwise from the file it was stored from."""
    return catalog.track(match["id"]) or tags(library_path(match["file"]))


def same_recording(artist, title):
    """A key that two files of one recording share: their tags, ignoring case,
    punctuation and a redundant "(Original Mix)"."""
    title = re.sub(r"[\s(\[-]*original mix[)\]]?\s*$", "", title, flags=re.I)
    return re.sub(r"[\W_]+", " ", f"{artist or ''}|{title}".casefold()).strip()


def join_matches(matches, key=lambda m: m["file"]):
    """The best match per chunk, with a track's neighbouring chunks joined into
    one entry. `key` says which matches are the same track."""
    best = {}
    for m in matches:
        if m["score"] >= MIN_SCORE and (m["chunk"] not in best or m["score"] > best[m["chunk"]]["score"]):
            best[m["chunk"]] = m
    entries = []
    for m in sorted(best.values(), key=lambda m: m["start"]):
        last = entries[-1] if entries else None
        if last and key(last["chunks"][0]) == key(m) and m["start"] - last["stop"] <= GAP_SECONDS:
            last["stop"] = max(last["stop"], m["stop"])
            last["chunks"].append(m)
        else:
            entries.append({"start": m["start"], "stop": m["stop"], "chunks": [m]})
    return [e for e in entries if len(e["chunks"]) >= 2 or max(c["score"] for c in e["chunks"]) >= STRONG]


def identify(path: str, library_path=lambda file: file):
    """The tracks in the mix at `path`, in the order they play. Files are
    looked up through `library_path` (for running outside the container)."""
    matches = list(parse(panako.monitor(path)))
    found = {}
    for m in matches:
        if m["score"] >= MIN_SCORE and m["file"] not in found:
            found[m["file"]] = describe(m, library_path)
    recording = {file: same_recording(artist, title) for file, (artist, title, _) in found.items()}
    tracks = []
    for e in join_matches(matches, key=lambda m: recording[m["file"]]):
        # Named after the file that matched best, when there are copies.
        best = max(e["chunks"], key=lambda c: c["score"])
        artist, title, label = found[best["file"]]
        factors = [c["time_factor"] for c in e["chunks"]]
        tracks.append({
            "artist": artist,
            "title": title,
            "label": label,
            "startSeconds": round(e["start"]),
            "endSeconds": round(e["stop"]),
            "score": round(best["score"]),
            # The track's speed in the mix against the original's, as a percentage change.
            "tempo": round((sum(factors) / len(factors) - 1) * 100, 1),
            "file": best["file"],
        })
    return tracks
