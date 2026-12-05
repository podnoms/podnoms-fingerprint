"""What's known about the tracks in the index that came from uploaded prints:
their tags, by Panako's ID for them, and which upload brought them. Tracks
stored from audio here (the spike's library) aren't in it; their tags are read
from the files.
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
            -- loading, ready or failed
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
            library_id INTEGER NOT NULL REFERENCES library(id)
        );
        """
    )
    return db


def add_library(name: str, tracks: list[dict]) -> int:
    """Records an upload and its tracks (the latest upload's tags win), as loading."""
    with _lock, connect() as db:
        library_id = db.execute(
            "INSERT INTO library (name, added_at, tracks, state) VALUES (?, ?, ?, 'loading')",
            (name, time.time(), len(tracks)),
        ).lastrowid
        db.executemany(
            "INSERT INTO track (id, artist, title, label, duration, library_id) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET artist = excluded.artist, title = excluded.title,"
            " label = excluded.label, duration = excluded.duration, library_id = excluded.library_id",
            [(t["id"], t.get("artist"), t["title"], t.get("label"), t.get("duration"), library_id) for t in tracks],
        )
        return library_id


def update_library(library_id: int, **fields):
    with _lock, connect() as db:
        columns = ", ".join(f"{key} = ?" for key in fields)
        db.execute(f"UPDATE library SET {columns} WHERE id = ?", (*fields.values(), library_id))


def fail_unfinished():
    """Uploads that were loading when the service stopped never finished."""
    with _lock, connect() as db:
        db.execute("UPDATE library SET state = 'failed', error = 'Interrupted' WHERE state = 'loading'")


def track(track_id: int):
    """(artist, title, label) for a track from uploaded prints, or None."""
    with connect() as db:
        row = db.execute("SELECT artist, title, label FROM track WHERE id = ?", (track_id,)).fetchone()
    return (row["artist"], row["title"], row["label"]) if row else None


def summary():
    with connect() as db:
        tracks = db.execute("SELECT count(*) FROM track").fetchone()[0]
        libraries = [dict(row) for row in db.execute("SELECT * FROM library ORDER BY added_at DESC")]
    return {"tracks": tracks, "libraries": libraries}
