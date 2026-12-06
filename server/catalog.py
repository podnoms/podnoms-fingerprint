"""What's known about the tracks in the index that came from uploaded prints:
their tags, by Panako's ID for them, and which libraries brought them. A
library is an admin's upload of a prints file, or everything one DJ has sent
from the platform's page, which arrives in batches. A track can be in several
libraries (two DJs with the same file); it stays in the index while any of
them has it. Tracks stored from audio here (the spike's library) aren't in
it; their tags are read from the files.
"""
import os
import sqlite3
import threading
import time

PATH = os.environ.get("CATALOG_PATH", "/data/catalog.sqlite3")
_lock = threading.Lock()


def connect():
    db = sqlite3.connect(PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS library (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            added_at REAL NOT NULL,
            tracks INTEGER NOT NULL,
            -- loading, ready, failed or removing
            state TEXT NOT NULL,
            stored INTEGER NOT NULL DEFAULT 0,
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS track (
            id INTEGER PRIMARY KEY,
            artist TEXT,
            title TEXT NOT NULL,
            label TEXT,
            duration REAL,
            -- The library that last sent it (whose tags these are).
            library_id INTEGER NOT NULL REFERENCES library(id)
        );
        CREATE TABLE IF NOT EXISTS library_track (
            library_id INTEGER NOT NULL REFERENCES library(id),
            track_id INTEGER NOT NULL REFERENCES track(id),
            PRIMARY KEY (library_id, track_id)
        );
        CREATE INDEX IF NOT EXISTS library_track_track ON library_track (track_id);
        """
    )
    # Before library_track, each track had the one library.
    if db.execute("PRAGMA user_version").fetchone()[0] < 1:
        with db:
            db.execute("INSERT OR IGNORE INTO library_track (library_id, track_id) SELECT library_id, id FROM track")
            db.execute("PRAGMA user_version = 1")
    return db


class NoSuchLibrary(Exception):
    pass


def add_library(name: str, tracks: list[dict], library_id: int | None = None) -> int:
    """Records an upload's tracks (the latest upload's tags win) as loading, in
    a new library or, with `library_id`, adding to that one."""
    with _lock, connect() as db:
        if library_id is None:
            library_id = db.execute(
                "INSERT INTO library (name, added_at, tracks, state) VALUES (?, ?, 0, 'loading')",
                (name, time.time()),
            ).lastrowid
        else:
            row = db.execute("SELECT state FROM library WHERE id = ?", (library_id,)).fetchone()
            if not row or row["state"] == "removing":
                raise NoSuchLibrary(library_id)
            db.execute("UPDATE library SET state = 'loading', error = NULL WHERE id = ?", (library_id,))
        db.executemany(
            "INSERT INTO track (id, artist, title, label, duration, library_id) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET artist = excluded.artist, title = excluded.title,"
            " label = excluded.label, duration = excluded.duration, library_id = excluded.library_id",
            [(t["id"], t.get("artist"), t["title"], t.get("label"), t.get("duration"), library_id) for t in tracks],
        )
        db.executemany(
            "INSERT OR IGNORE INTO library_track (library_id, track_id) VALUES (?, ?)",
            [(library_id, t["id"]) for t in tracks],
        )
        db.execute(
            "UPDATE library SET tracks = (SELECT count(*) FROM library_track WHERE library_id = ?) WHERE id = ?",
            (library_id, library_id),
        )
        return library_id


def update_library(library_id: int, **fields):
    with _lock, connect() as db:
        columns = ", ".join(f"{key} = ?" for key in fields)
        db.execute(f"UPDATE library SET {columns} WHERE id = ?", (*fields.values(), library_id))


def finish_loading(library_id: int, error: str | None = None):
    """Ready, or failed with `error`, unless it's being removed meanwhile."""
    with _lock, connect() as db:
        db.execute(
            "UPDATE library SET state = ?, error = ? WHERE id = ? AND state != 'removing'",
            ("failed" if error else "ready", error, library_id),
        )


def add_stored(library_id: int, count: int):
    with _lock, connect() as db:
        db.execute("UPDATE library SET stored = min(tracks, stored + ?) WHERE id = ?", (count, library_id))


def fail_unfinished():
    """Uploads that were loading when the service stopped never finished;
    removals carry on (see prints.resume_removals)."""
    with _lock, connect() as db:
        db.execute("UPDATE library SET state = 'failed', error = 'Interrupted' WHERE state = 'loading'")


def track(track_id: int):
    """(artist, title, label) for a track from uploaded prints, or None."""
    with connect() as db:
        row = db.execute("SELECT artist, title, label FROM track WHERE id = ?", (track_id,)).fetchone()
    return (row["artist"], row["title"], row["label"]) if row else None


def known(ids: list[int]) -> list[int]:
    """Those of `ids` the index has from uploaded prints."""
    found = []
    with connect() as db:
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            marks = ",".join("?" * len(chunk))
            found += [row[0] for row in db.execute(f"SELECT id FROM track WHERE id IN ({marks})", chunk)]
    return found


def start_removing(library_id: int) -> bool:
    """Marks a library as being removed; False if there's no such library."""
    with _lock, connect() as db:
        return db.execute("UPDATE library SET state = 'removing' WHERE id = ?", (library_id,)).rowcount > 0


def removing() -> list[int]:
    with connect() as db:
        return [row[0] for row in db.execute("SELECT id FROM library WHERE state = 'removing'")]


def only_in(library_id: int) -> list[int]:
    """The library's tracks no other library has."""
    with connect() as db:
        return [
            row[0]
            for row in db.execute(
                "SELECT track_id FROM library_track mine WHERE library_id = ? AND NOT EXISTS"
                " (SELECT 1 FROM library_track other WHERE other.track_id = mine.track_id AND other.library_id != ?)",
                (library_id, library_id),
            )
        ]


def remove_library(library_id: int, candidates: list[int]) -> list[int]:
    """Forgets the library, and those of `candidates` (taken out of the index)
    that no other library has now; returns those. Tracks other libraries have
    keep their tags, now theirs."""
    with _lock, connect() as db:
        still = set(candidates)
        others = set()
        for start in range(0, len(candidates), 500):
            chunk = candidates[start : start + 500]
            others |= {
                row[0]
                for row in db.execute(
                    f"SELECT track_id FROM library_track WHERE library_id != ? AND track_id IN ({','.join('?' * len(chunk))})",
                    (library_id, *chunk),
                )
            }
        gone = sorted(still - others)
        db.execute("DELETE FROM library_track WHERE library_id = ?", (library_id,))
        for start in range(0, len(gone), 500):
            chunk = gone[start : start + 500]
            db.execute(f"DELETE FROM track WHERE id IN ({','.join('?' * len(chunk))})", chunk)
        db.execute(
            "UPDATE track SET library_id = (SELECT min(library_id) FROM library_track WHERE track_id = track.id)"
            " WHERE library_id = ?",
            (library_id,),
        )
        db.execute("DELETE FROM library WHERE id = ?", (library_id,))
        return gone


def has_library(library_id: int) -> bool:
    """Whether there's such a library, not being removed."""
    with connect() as db:
        row = db.execute("SELECT state FROM library WHERE id = ?", (library_id,)).fetchone()
    return bool(row) and row["state"] != "removing"


def in_other_library(track_id: int, library_id: int | None) -> bool:
    """Whether a library other than this one has the track."""
    with connect() as db:
        return db.execute(
            "SELECT 1 FROM library_track WHERE track_id = ? AND library_id IS NOT ?", (track_id, library_id)
        ).fetchone() is not None


def remove_tracks(library_id: int, ids: list[int]) -> list[int]:
    """Takes `ids` out of the library, and forgets those no other library has
    (taken out of the index); returns those. The rest keep their tags, now
    another library's."""
    with _lock, connect() as db:
        gone = []
        for track_id in ids:
            if not db.execute(
                "DELETE FROM library_track WHERE library_id = ? AND track_id = ?", (library_id, track_id)
            ).rowcount:
                continue
            other = db.execute("SELECT min(library_id) FROM library_track WHERE track_id = ?", (track_id,)).fetchone()[0]
            if other is None:
                db.execute("DELETE FROM track WHERE id = ?", (track_id,))
                gone.append(track_id)
            else:
                db.execute("UPDATE track SET library_id = ? WHERE id = ? AND library_id = ?", (other, track_id, library_id))
        count = db.execute("SELECT count(*) FROM library_track WHERE library_id = ?", (library_id,)).fetchone()[0]
        db.execute("UPDATE library SET tracks = ?, stored = min(stored, ?) WHERE id = ?", (count, count, library_id))
        return gone


def summary():
    with connect() as db:
        tracks = db.execute("SELECT count(*) FROM track").fetchone()[0]
        libraries = [dict(row) for row in db.execute("SELECT * FROM library ORDER BY added_at DESC")]
    return {"tracks": tracks, "libraries": libraries}
