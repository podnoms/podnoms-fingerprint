"""Prints files: a library's fingerprints and tags, without its audio.

A DJ makes one from their music folder (`make`, the `prints` command), and an
admin uploads it to the platform, which hands it to this service to `load`
into the index. It's a .tar.gz of:

    manifest.json     {"format": "podnoms-prints", "version": 1, "tracks": [
                         {"id": 1553565415, "artist": ..., "title": ...,
                          "label": ..., "duration": 325.7}, ...]}
    prints/<id>.tdb   Panako's fingerprints for that track, a line each:
                      "<hash> <id> <time> <frequency>"

IDs are Panako's, a hash of the file's contents, so the same file gives the
same ID wherever it's printed, and uploading it twice stores it once. Nothing
says where the files were: no paths or file names.
"""
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import time

import catalog
import panako
from tags import describe_tags, tags

FORMAT = "podnoms-prints"
VERSION = 1
AUDIO = {".mp3", ".flac", ".wav", ".aif", ".aiff", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".alac"}

# Where uploaded prints are kept once loaded, as Panako's cache folder.
PRINTS_DIR = os.environ.get("PRINTS_DIR", "/data/prints")
MAX_ID = 2**31 - 1
# A track of a few hours makes a few hundred thousand prints.
MAX_PRINT_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
MAX_FIELD = 500
PRINT_LINE = re.compile(rb"^(\d{1,20}) (\d{1,10}) (\d{1,10}) (\d{1,10}) ?$")
PRINT_NAME = re.compile(r"^prints/(\d{1,10})\.tdb$")


class PrintsError(Exception):
    """Something wrong with an uploaded prints file, said for the admin."""


class LibraryGone(PrintsError):
    """The library prints were to be added to has been removed."""


# ---- Making prints (the `prints` command) ----


def audio_files(folder: str):
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() in AUDIO and not name.startswith("."):
                yield os.path.join(root, name)


def make(folder: str, out: str, work: str, processes: int):
    """Prints every audio file in `folder` into a prints file at `out`. Prints
    are kept in `work` between runs, so running it again after adding music
    only prints the new files."""
    files = list(audio_files(folder))
    if not files:
        sys.exit(f"No audio files in {folder}")
    os.makedirs(work, exist_ok=True)
    print(f"Fingerprinting {len(files)} files with {processes} processes. Files printed before are skipped.", flush=True)

    done = 0
    lock = threading.Lock()
    failures = []

    def run(chunk):
        nonlocal done
        try:
            for line in panako.store(chunk, work, 7 * 24 * 3600, PANAKO_STORAGE="FILE", PANAKO_CACHE_FOLDER=work):
                if re.match(r"^\d+; \d+; ", line):
                    with lock:
                        done += 1
                        if done % 25 == 0 or done == len(files):
                            print(f"  {done} of {len(files)}", flush=True)
        except Exception as error:  # noqa: BLE001 - reported once all are done
            failures.append(error)

    threads = [threading.Thread(target=run, args=(files[i::processes],)) for i in range(processes) if files[i::processes]]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if failures:
        sys.exit(f"Fingerprinting failed: {failures[0]}")

    # Panako notes each file it printed in <id>_meta_data.txt: ID, length, prints, path.
    wanted = set(files)
    tracks = []
    for name in os.listdir(work):
        if not name.endswith("_meta_data.txt"):
            continue
        with open(os.path.join(work, name), encoding="utf-8", errors="replace") as f:
            lines = f.read().split("\n")
        if len(lines) < 4 or lines[3] not in wanted or int(lines[2] or 0) == 0:
            continue
        track_id = int(lines[0])
        if not os.path.exists(os.path.join(work, f"{track_id}.tdb")):
            continue
        artist, title, label = tags(lines[3])
        duration = round(float(lines[1]), 1) if re.match(r"^\d+(\.\d+)?$", lines[1]) else None
        tracks.append({"id": track_id, "artist": artist, "title": title, "label": label, "duration": duration})

    # One file each: copies of a file share an ID.
    tracks = list({t["id"]: t for t in tracks}.values())
    write(out, tracks, work)
    skipped = len(files) - len(tracks)
    print(f"Wrote {out}: {len(tracks)} tracks" + (f" ({skipped} files skipped: copies, or no audio)" if skipped else ""))


def write(out: str, tracks: list[dict], work: str):
    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tracks": [{k: v for k, v in t.items() if not k.startswith("_")} for t in tracks],
    }
    partial = f"{out}.partial"
    with tarfile.open(partial, "w:gz") as archive:
        data = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(data)
        info.mtime = int(time.time())
        archive.addfile(info, io.BytesIO(data))
        for t in tracks:
            archive.add(os.path.join(work, f"{t['id']}.tdb"), arcname=f"prints/{t['id']}.tdb", recursive=False)
    os.replace(partial, out)


# ---- Loading prints (POST /prints) ----

_loading = threading.Lock()


def text(value, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_FIELD:
        if required:
            raise PrintsError("A track in the manifest has no title")
        return None
    return value.strip()


def read_manifest(data: bytes):
    try:
        manifest = json.loads(data)
    except ValueError as error:
        raise PrintsError("manifest.json isn't valid JSON") from error
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise PrintsError("This isn't a prints file")
    if manifest.get("version") != VERSION:
        raise PrintsError(f"Prints file version {manifest.get('version')} isn't supported")
    tracks = {}
    for t in manifest.get("tracks") or []:
        if not isinstance(t, dict) or not isinstance(t.get("id"), int) or not 0 < t["id"] <= MAX_ID:
            raise PrintsError("A track in the manifest has no valid ID")
        duration = t.get("duration")
        # Cleaned here, whatever made the file (the browser sends tags as read).
        artist, title, label = describe_tags(text(t.get("artist")), text(t.get("title"), required=True), text(t.get("label")))
        tracks[t["id"]] = {
            "id": t["id"],
            "artist": artist,
            "title": title,
            "label": label,
            "duration": float(duration) if isinstance(duration, (int, float)) else None,
        }
    return tracks


def check_print(source, track_id: int, target):
    """Copies one track's prints from `source` to `target`, checking every line
    is a print of that track."""
    size = 0
    for line in source:
        size += len(line)
        if size > MAX_PRINT_BYTES:
            raise PrintsError(f"The prints of track {track_id} are too big")
        stripped = line.rstrip(b"\r\n")
        if not stripped:
            continue
        match = PRINT_LINE.match(stripped)
        if not match or int(match.group(2)) != track_id:
            raise PrintsError(f"The prints of track {track_id} aren't in Panako's format")
        target.write(stripped + b"\n")


def unpack(archive_path: str, staging: str):
    """The manifest's tracks that have prints, with their prints checked and
    written to `staging`."""
    manifest = None
    printed = set()
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise PrintsError("The prints file holds something other than files")
                if member.name == "manifest.json":
                    if member.size > MAX_MANIFEST_BYTES:
                        raise PrintsError("manifest.json is too big")
                    manifest = read_manifest(archive.extractfile(member).read())
                    continue
                match = PRINT_NAME.match(member.name)
                if not match or not 0 < int(match.group(1)) <= MAX_ID:
                    raise PrintsError(f"Unexpected file in the prints file: {member.name[:100]}")
                track_id = int(match.group(1))
                with open(os.path.join(staging, f"{track_id}.tdb"), "wb") as target:
                    check_print(archive.extractfile(member), track_id, target)
                printed.add(track_id)
    except (tarfile.TarError, EOFError, OSError) as error:
        raise PrintsError("The prints file isn't a .tar.gz, or is damaged") from error
    if manifest is None:
        raise PrintsError("The prints file has no manifest.json")
    tracks = [t for track_id, t in manifest.items() if track_id in printed]
    if not tracks:
        raise PrintsError("The prints file has no tracks")
    return tracks


def load(archive_path: str, name: str, library_id: int | None = None):
    """Checks the prints file and keeps its prints, then adds them to the index
    in the background (see catalog.summary for how it's going). With
    `library_id` they're added to that library (a DJ's batches all go to
    theirs). Returns the library's ID in the catalog."""
    os.makedirs(PRINTS_DIR, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".upload-", dir=PRINTS_DIR)
    try:
        tracks = unpack(archive_path, staging)
        return keep(staging, tracks, name, library_id)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def keep(staging: str, tracks: list[dict], name: str, library_id: int | None) -> int:
    """Moves the tracks' prints from `staging` into PRINTS_DIR, records them in
    the library and adds them to the index in the background."""
    for t in tracks:
        os.replace(os.path.join(staging, f"{t['id']}.tdb"), os.path.join(PRINTS_DIR, f"{t['id']}.tdb"))
    try:
        library_id = catalog.add_library(name, tracks, library_id)
    except catalog.NoSuchLibrary:
        raise LibraryGone("That library has been removed") from None
    with _pending_lock:
        _pending[library_id] = _pending.get(library_id, 0) + 1
    threading.Thread(target=store, args=(library_id, [t["id"] for t in tracks]), daemon=True).start()
    return library_id


# Stores queued or running per library, so it's only ready once all are done.
_pending: dict[int, int] = {}
_pending_lock = threading.Lock()

STORED_LINE = re.compile(r"^\d+; \d+; ")
DELETED_LINE = re.compile(r"^\d+/\d+;(?!.*skipped)", re.I)


def _index(run, ids: list[int], line: re.Pattern, on_line=lambda: None) -> int:
    """Runs Panako's store or delete over the prints of `ids`; how many it did."""
    with tempfile.TemporaryDirectory(dir=PRINTS_DIR, prefix=".index-") as scratch:
        done = 0
        for text_line in run(
            [os.path.join(PRINTS_DIR, f"{track_id}.tdb") for track_id in ids], scratch, 6 * 3600,
            PANAKO_LMDB_FOLDER=panako.LMDB_FOLDER, PANAKO_CACHE_FOLDER=PRINTS_DIR,
            PANAKO_USE_CACHED_PRINTS="TRUE", PANAKO_CACHE_TO_FILE="FALSE",
        ):
            if line.match(text_line):
                done += 1
                on_line()
        return done


def store(library_id: int, ids: list[int]):
    """Adds the prints to Panako's index, one upload (or removal) at a time.
    Tracks it already has are skipped, and count as stored."""
    with _loading:
        # Any taken out of the catalog while this waited (a clip removed
        # straight after it was added) stay out of the index.
        ids = catalog.known(ids)
        stored = 0

        def counted():
            nonlocal stored
            stored += 1
            if stored % 50 == 0:
                catalog.add_stored(library_id, 50)

        failed = None
        try:
            _index(panako.store, ids, STORED_LINE, counted)
        except Exception as error:  # noqa: BLE001 - recorded for the admin
            failed = str(error)[:500]
        catalog.add_stored(library_id, stored % 50)
        with _pending_lock:
            _pending[library_id] -= 1
            last = _pending[library_id] == 0
            if last:
                del _pending[library_id]
        if failed or last:
            catalog.finish_loading(library_id, failed)


def remove(library_id: int) -> bool:
    """Starts taking a library out of the index; False if there's no such library."""
    if not catalog.start_removing(library_id):
        return False
    threading.Thread(target=_remove, args=(library_id,), daemon=True).start()
    return True


def _remove(library_id: int):
    """Deletes the library's tracks that no other library has from the index,
    then forgets them; any another library sent meanwhile are stored again."""
    with _loading:
        try:
            candidates = catalog.only_in(library_id)
            if candidates:
                _index(panako.delete, candidates, DELETED_LINE)
            gone = catalog.remove_library(library_id, candidates)
            kept = sorted(set(candidates) - set(gone))
            if kept:
                _index(panako.store, kept, STORED_LINE)
            for track_id in gone:
                try:
                    os.remove(os.path.join(PRINTS_DIR, f"{track_id}.tdb"))
                except FileNotFoundError:
                    pass
            print(f"removed library {library_id}: {len(gone)} tracks out of the index", flush=True)
        except Exception as error:  # noqa: BLE001 - left marked for another go
            print(f"removing library {library_id} failed: {error}", flush=True)
            catalog.update_library(library_id, error=str(error)[:500])


def remove_tracks(library_id: int, ids: list[int]) -> bool:
    """Starts taking some of a library's tracks out of the index, those no other
    library has; False if there's no such library."""
    if not catalog.has_library(library_id):
        return False
    threading.Thread(target=_remove_tracks, args=(library_id, ids), daemon=True).start()
    return True


def _remove_tracks(library_id: int, ids: list[int]):
    with _loading:
        try:
            wanted = set(ids)
            candidates = [track_id for track_id in catalog.only_in(library_id) if track_id in wanted]
            if candidates:
                _index(panako.delete, candidates, DELETED_LINE)
            gone = catalog.remove_tracks(library_id, ids)
            kept = sorted(set(candidates) - set(gone))
            if kept:
                _index(panako.store, kept, STORED_LINE)
            for track_id in gone:
                try:
                    os.remove(os.path.join(PRINTS_DIR, f"{track_id}.tdb"))
                except FileNotFoundError:
                    pass
            print(f"removed {len(gone)} tracks of library {library_id} from the index", flush=True)
        except Exception as error:  # noqa: BLE001 - recorded for the admin
            print(f"removing tracks of library {library_id} failed: {error}", flush=True)
            catalog.update_library(library_id, error=str(error)[:500])


def resume_removals():
    """Removals the service stopped in the middle of, started again."""
    for library_id in catalog.removing():
        threading.Thread(target=_remove, args=(library_id,), daemon=True).start()
