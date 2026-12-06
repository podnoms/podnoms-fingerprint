"""podnoms-fingerprint's HTTP service, for podnoms-platform.

    GET  /health                         -> {"ok": true, "web": "<version>"}, the
                                            browser fingerprinter's version (a
                                            hash of its files), null without it
    GET  /web/<file>                     -> the browser fingerprinter (web/dist):
                                            worker.js and wasm/*, for the
                                            platform to serve its page
    GET  /library                        -> {"tracks": 2576, "libraries": [...]}
    POST /identify {"path": "masters/<episode id>.mka"}
                                         -> {"tracks": [...], "seconds": 53.1}
         with "stream": true            -> lines of JSON as it goes: {"at": 120.0}
                                            (seconds into the mix so far), then
                                            the result above or {"error": ...}
    POST /tune {"path": ..., "startSeconds": 840, "engine": "panako" | "shazam"}
                                         -> {"match": {...} | null}, or 503
                                            {"error": "busy"} while Shazam limits us
    POST /prints {"path": "track-id/<upload id>.tar.gz", "name": "House"}
                                         -> 202 {"library": 3}, loading in the
                                            background; 422 {"error": ...} if
                                            the file's no good. With "library":
                                            3, added to that library instead.
    POST /prints/known {"ids": [...]}    -> {"known": [...]}: which of up to
                                            2000 track IDs the index has
    POST /prints/clip {"path": "masters/<episode id>.mka", "startSeconds": 507,
         "endSeconds": 1666, "artist": ..., "title": ..., "name": "From tracklists"}
                                         -> {"library": 4, "track": 123}: that
                                            stretch of the episode printed and
                                            added (see clips.py), in a new library
                                            or with "library": 4 that one; 410 if
                                            that library's gone, 422 if it can't be
    DELETE /prints/<library id>/<track id>
                                         -> 202, the track leaving the library
                                            (and the index, unless another
                                            library has it) in the background; 404
    DELETE /prints/<library id>          -> 202, its tracks no other library has
                                            leaving the index in the background
                                            (state "removing" meanwhile); 404

Every request but /health needs `Authorization: Bearer <FINGERPRINT_SECRET>`.
Paths are inside MEDIA_DIR (the platform's media folder, mounted read-only):
an episode's master or MP3, or a prints file the platform staged. One
identification runs at a time.
"""
import hashlib
import hmac
import json
import os
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import catalog
import clips
import prints
from identify import identify
from shazam import Busy
from tags import describe_tags
from tune import tune_at

SECRET = os.environ["FINGERPRINT_SECRET"]
MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")
PORT = int(os.environ.get("PORT", "8080"))
# An episode's master or MP3, by its ID: nothing else in the media folder.
ALLOWED = re.compile(r"^(masters/[\w-]+\.mka|audio/[\w-]+\.mp3)$")
# A prints file the platform staged for loading.
PRINTS_ALLOWED = re.compile(r"^track-id/[\w-]+\.tar\.gz$")
ENGINES = ("panako", "shazam")
# The browser fingerprinter, built into the image (web/ in the repo).
WEB_DIR = os.environ.get("WEB_DIR", "/app/web")
WEB_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".map": "application/json"}
MAX_KNOWN = 2000
_web = {"key": None, "version": None}


def web_files():
    """The fingerprinter's files by their served name (wasm/decoder.wasm)."""
    files = {}
    for root, _, names in os.walk(WEB_DIR):
        for name in names:
            path = os.path.join(root, name)
            files[os.path.relpath(path, WEB_DIR).replace(os.sep, "/")] = path
    return files


def web_version():
    """A hash of the fingerprinter's files, worked out again when they change."""
    files = web_files()
    if not files:
        return None
    key = tuple(sorted((name, os.stat(path).st_mtime_ns, os.stat(path).st_size) for name, path in files.items()))
    if _web["key"] != key:
        digest = hashlib.sha256()
        for name in sorted(files):
            digest.update(name.encode() + b"\0")
            with open(files[name], "rb") as f:
                digest.update(f.read())
        _web.update(key=key, version=digest.hexdigest()[:16])
    return _web["version"]
busy = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True, "web": web_version()})
        if not self.authorised():
            return self.reply(401, {"error": "unauthorised"})
        if self.path == "/library":
            return self.reply(200, catalog.summary())
        if self.path.startswith("/web/"):
            return self.send_web(self.path[len("/web/"):])
        self.reply(404, {"error": "not found"})

    def send_web(self, name):
        # Only the folder's own files, by name: nothing built from the path.
        path = web_files().get(name)
        if not path:
            return self.reply(404, {"error": "not found"})
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", WEB_TYPES.get(os.path.splitext(name)[1], "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self):
        if not self.authorised():
            return self.reply(401, {"error": "unauthorised"})
        track = re.fullmatch(r"/prints/(\d{1,10})/(\d{1,10})", self.path)
        if track:
            library, track_id = int(track.group(1)), int(track.group(2))
            if not prints.remove_tracks(library, [track_id]):
                return self.reply(404, {"error": "no such library"})
            print(f"removing track {track_id} of library {library}", flush=True)
            return self.reply(202, {"removing": track_id})
        match = re.fullmatch(r"/prints/(\d{1,10})", self.path)
        if not match:
            return self.reply(404, {"error": "not found"})
        if not prints.remove(int(match.group(1))):
            return self.reply(404, {"error": "no such library"})
        print(f"removing library {match.group(1)}", flush=True)
        self.reply(202, {"removing": int(match.group(1))})

    def authorised(self):
        auth = self.headers.get("Authorization", "")
        return hmac.compare_digest(auth.encode(), f"Bearer {SECRET}".encode())

    def do_POST(self):
        if not self.authorised():
            return self.reply(401, {"error": "unauthorised"})
        if self.path not in ("/identify", "/tune", "/prints", "/prints/known", "/prints/clip"):
            return self.reply(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "invalid JSON"})
        if not isinstance(body, dict):
            return self.reply(400, {"error": "invalid JSON"})
        if self.path == "/prints/known":
            ids = body.get("ids")
            if not isinstance(ids, list) or len(ids) > MAX_KNOWN or not all(isinstance(i, int) and 0 < i < 2**31 for i in ids):
                return self.reply(400, {"error": f"ids must be up to {MAX_KNOWN} track IDs"})
            return self.reply(200, {"known": catalog.known(ids)})
        relative = body.get("path")
        if self.path == "/prints":
            return self.load_prints(relative, body.get("name"), body.get("library"))
        if self.path == "/prints/clip":
            return self.add_clip(relative, body)
        if not isinstance(relative, str) or not ALLOWED.match(relative):
            return self.reply(400, {"error": "path must be masters/<id>.mka or audio/<id>.mp3"})
        path = os.path.join(MEDIA_DIR, relative)
        if not os.path.isfile(path):
            return self.reply(404, {"error": "no such file"})
        if self.path == "/tune":
            start = body.get("startSeconds")
            engine = body.get("engine", "panako")
            if not isinstance(start, (int, float)) or start < 0:
                return self.reply(400, {"error": "startSeconds must be a number of seconds"})
            if engine not in ENGINES:
                return self.reply(400, {"error": f"engine must be one of {', '.join(ENGINES)}"})
            try:
                match, heard = tune_at(engine, path, start)
                print(f"tune {engine} {relative} @{start:.1f}s -> {match and (match['artist'], match['title'])} {heard}", flush=True)
                return self.reply(200, {"match": match})
            except Busy:
                print(f"tune {engine} {relative} @{start:.1f}s -> rate limited", flush=True)
                return self.reply(503, {"error": "busy"})
            except subprocess.SubprocessError:
                return self.reply(500, {"error": "couldn't cut the clip"})
            except Exception as error:  # Shazam's side: refused, changed, unreachable
                return self.reply(502, {"error": f"Shazam failed: {error}"})
        if body.get("stream") is True:
            return self.identify_streaming(path)
        with busy:
            started = time.monotonic()
            try:
                tracks = identify(path)
            except subprocess.TimeoutExpired:
                return self.reply(504, {"error": "identification took too long"})
            except subprocess.CalledProcessError as error:
                return self.reply(500, {"error": "panako failed", "detail": (error.stderr or "")[-500:]})
        self.reply(200, {"tracks": tracks, "seconds": round(time.monotonic() - started, 1)})

    def identify_streaming(self, path):
        """/identify, answered a line of JSON at a time: how far it has got
        (at most every 2 s), then the tracks, or why it failed. The response
        ends when the connection closes."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.close_connection = True

        def send(line):
            self.wfile.write(json.dumps(line).encode() + b"\n")
            self.wfile.flush()

        last = 0.0

        def progress(seconds):
            nonlocal last
            if time.monotonic() - last >= 2:
                last = time.monotonic()
                send({"at": seconds})

        send({"at": 0})
        with busy:
            started = time.monotonic()
            try:
                tracks = identify(path, on_progress=progress)
            except subprocess.TimeoutExpired:
                return send({"error": "identification took too long"})
            except subprocess.CalledProcessError as error:
                return send({"error": "panako failed", "detail": (error.stderr or "")[-500:]})
        send({"tracks": tracks, "seconds": round(time.monotonic() - started, 1)})

    def load_prints(self, relative, name, library):
        if not isinstance(relative, str) or not PRINTS_ALLOWED.match(relative):
            return self.reply(400, {"error": "path must be track-id/<id>.tar.gz"})
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            return self.reply(400, {"error": "name must be a short description"})
        if library is not None and (not isinstance(library, int) or library <= 0):
            return self.reply(400, {"error": "library must be a library's ID"})
        path = os.path.join(MEDIA_DIR, relative)
        if not os.path.isfile(path):
            return self.reply(404, {"error": "no such file"})
        try:
            library = prints.load(path, name.strip(), library)
        except prints.PrintsError as error:
            return self.reply(422, {"error": str(error)})
        print(f"prints {relative} -> library {library}", flush=True)
        self.reply(202, {"library": library})

    def add_clip(self, relative, body):
        start, end = body.get("startSeconds"), body.get("endSeconds")
        artist, title = body.get("artist"), body.get("title")
        name, library = body.get("name"), body.get("library")
        if not isinstance(relative, str) or not ALLOWED.match(relative):
            return self.reply(400, {"error": "path must be masters/<id>.mka or audio/<id>.mp3"})
        if not all(isinstance(t, (int, float)) and 0 <= t < 48 * 3600 for t in (start, end)) or end <= start:
            return self.reply(400, {"error": "startSeconds and endSeconds must be seconds, ending after it starts"})
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            return self.reply(400, {"error": "title must be the track's title"})
        if artist is not None and (not isinstance(artist, str) or len(artist) > 500):
            return self.reply(400, {"error": "artist must be the track's artist"})
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            return self.reply(400, {"error": "name must be a short description"})
        if library is not None and (not isinstance(library, int) or library <= 0):
            return self.reply(400, {"error": "library must be a library's ID"})
        path = os.path.join(MEDIA_DIR, relative)
        if not os.path.isfile(path):
            return self.reply(404, {"error": "no such file"})
        artist, title, _ = describe_tags((artist or "").strip() or None, title.strip(), None)
        try:
            library, track_id = clips.add(path, relative, start, end, artist, title, name.strip(), library)
        except prints.LibraryGone as error:
            return self.reply(410, {"error": str(error)})
        except prints.PrintsError as error:
            return self.reply(422, {"error": str(error)})
        except subprocess.SubprocessError:
            return self.reply(500, {"error": "couldn't fingerprint the clip"})
        print(f"clip {relative} {start:g}-{end:g}s -> track {track_id} in library {library}", flush=True)
        self.reply(200, {"library": library, "track": track_id})

    def log_message(self, format, *args):
        print(f"{self.address_string()} {format % args}", flush=True)


def serve():
    catalog.fail_unfinished()
    prints.resume_removals()
    print(f"podnoms-fingerprint listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()


if __name__ == "__main__":
    serve()
