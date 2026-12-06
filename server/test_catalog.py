"""Tests for the catalog of uploaded tracks and reading prints files'
manifests. Run from server/: python3 -m unittest"""
import json
import os
import sqlite3
import tempfile
import unittest

os.environ.setdefault("CATALOG_PATH", os.path.join(tempfile.mkdtemp(), "catalog.sqlite3"))

import catalog  # noqa: E402
import clips  # noqa: E402
import prints  # noqa: E402


def track(track_id, title="T", artist=None):
    return {"id": track_id, "artist": artist, "title": title, "label": None, "duration": 10.0}


class CatalogTest(unittest.TestCase):
    def setUp(self):
        catalog.PATH = os.path.join(tempfile.mkdtemp(), "catalog.sqlite3")

    def test_a_library_takes_batches(self):
        library = catalog.add_library("dj", [track(1), track(2)])
        self.assertEqual(catalog.add_library("dj", [track(2), track(3)], library), library)
        [row] = catalog.summary()["libraries"]
        self.assertEqual((row["tracks"], row["state"]), (3, "loading"))
        self.assertEqual(sorted(catalog.known([1, 3, 4])), [1, 3])

    def test_a_removed_library_takes_no_more(self):
        library = catalog.add_library("dj", [track(1)])
        self.assertTrue(catalog.start_removing(library))
        with self.assertRaises(catalog.NoSuchLibrary):
            catalog.add_library("dj", [track(2)], library)
        with self.assertRaises(catalog.NoSuchLibrary):
            catalog.add_library("dj", [track(2)], 999)

    def test_removing_keeps_tracks_another_library_has(self):
        mine = catalog.add_library("mine", [track(1), track(2, "Mine")])
        theirs = catalog.add_library("theirs", [track(2, "Theirs"), track(3)])
        self.assertEqual(catalog.only_in(mine), [1])
        self.assertEqual(catalog.remove_library(mine, catalog.only_in(mine)), [1])
        self.assertEqual(sorted(catalog.known([1, 2, 3])), [2, 3])
        self.assertEqual(catalog.track(2), (None, "Theirs", None))
        [row] = catalog.summary()["libraries"]
        self.assertEqual(row["id"], theirs)
        # Removing the other now takes its tracks too.
        self.assertEqual(catalog.remove_library(theirs, catalog.only_in(theirs)), [2, 3])
        self.assertEqual(catalog.summary(), {"tracks": 0, "libraries": []})

    def test_a_track_sent_again_during_a_removal_stays(self):
        mine = catalog.add_library("mine", [track(1), track(2)])
        candidates = catalog.only_in(mine)
        catalog.add_library("theirs", [track(2)])
        self.assertEqual(catalog.remove_library(mine, candidates), [1])
        self.assertEqual(catalog.known([1, 2]), [2])

    def test_a_removal_isnt_marked_ready_by_a_store(self):
        library = catalog.add_library("dj", [track(1)])
        catalog.start_removing(library)
        catalog.finish_loading(library)
        self.assertEqual(catalog.removing(), [library])

    def test_tracks_from_before_libraries_shared_keep_theirs(self):
        db = sqlite3.connect(catalog.PATH)
        db.executescript(
            """
            CREATE TABLE library (id INTEGER PRIMARY KEY, name TEXT NOT NULL, added_at REAL NOT NULL,
                tracks INTEGER NOT NULL, state TEXT NOT NULL, stored INTEGER NOT NULL DEFAULT 0, error TEXT);
            CREATE TABLE track (id INTEGER PRIMARY KEY, artist TEXT, title TEXT NOT NULL, label TEXT,
                duration REAL, library_id INTEGER NOT NULL REFERENCES library(id));
            INSERT INTO library VALUES (1, 'old', 0, 2, 'ready', 2, NULL);
            INSERT INTO track VALUES (10, NULL, 'A', NULL, 1.0, 1), (11, NULL, 'B', NULL, 1.0, 1);
            """
        )
        db.close()
        self.assertEqual(catalog.only_in(1), [10, 11])


    def test_single_tracks_leave_a_library(self):
        clips_library = catalog.add_library("From tracklists", [track(1), track(2, "Clip")])
        catalog.add_library("theirs", [track(2, "Theirs")])
        self.assertTrue(catalog.has_library(clips_library))
        self.assertTrue(catalog.in_other_library(2, clips_library))
        self.assertFalse(catalog.in_other_library(1, clips_library))
        self.assertTrue(catalog.in_other_library(1, None))
        self.assertEqual(catalog.remove_tracks(clips_library, [1, 2, 3]), [1])
        self.assertEqual(catalog.known([1, 2]), [2])
        mine = next(row for row in catalog.summary()["libraries"] if row["id"] == clips_library)
        self.assertEqual(mine["tracks"], 0)


class ClipTest(unittest.TestCase):
    def test_a_clip_keeps_its_id(self):
        first = clips.clip_id("masters/a.mka", 507, 1666)
        self.assertEqual(first, clips.clip_id("masters/a.mka", 507.0, 1666))
        self.assertNotEqual(first, clips.clip_id("masters/a.mka", 508, 1666))
        self.assertTrue(0 < first <= prints.MAX_ID)


class ManifestTest(unittest.TestCase):
    def manifest(self, **fields):
        return json.dumps({"format": "podnoms-prints", "version": 1, "tracks": [{"id": 5, "title": "T", **fields}]}).encode()

    def test_tags_are_cleaned_whoever_made_the_file(self):
        tracks = prints.read_manifest(self.manifest(artist="Simian Mobile Disco &amp; Co", title="TrentemÃ¸ller", label=" "))
        self.assertEqual(tracks[5]["artist"], "Simian Mobile Disco & Co")
        self.assertEqual(tracks[5]["title"], "Trentemøller")
        self.assertIsNone(tracks[5]["label"])

    def test_a_track_needs_a_title(self):
        with self.assertRaises(prints.PrintsError):
            prints.read_manifest(json.dumps({"format": "podnoms-prints", "version": 1, "tracks": [{"id": 5}]}).encode())


if __name__ == "__main__":
    unittest.main()
