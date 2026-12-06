"""Running Panako (built into the image) with the settings
everything here shares: its tempo-robust strategy, which matches tracks a DJ
has sped up or slowed down, and where its index lives.

Two of Panako's quirks are worked round here:

- With more than one thread, file storage (used to make prints) loses
  fingerprints: it queues them in a HashMap shared by every thread. So prints
  are made by several single-threaded processes side by side instead.
- A file named `<number>.<ext>` is taken to be the track with that ID, and
  with cached prints on, Panako reads `<number>.tdb` from the cache folder
  instead of decoding audio. That's how uploaded prints are loaded: by storing
  the .tdb files themselves.
"""
import os
import subprocess
import tempfile
import threading

DB_DIR = os.environ.get("PANAKO_DB_DIR", "/data/dbs")
LMDB_FOLDER = f"{DB_DIR}/panako_db"
# Where Panako kept the prints of what it stored from audio (the spike's library).
CACHE_FOLDER = f"{DB_DIR}/panako_cache"
THREADS = int(os.environ.get("PANAKO_THREADS", str(max(1, (os.cpu_count() or 2) - 2))))

JAVA = [
    "java", "--add-opens", "java.base/java.nio=ALL-UNNAMED", "--add-opens", "java.base/sun.nio.ch=ALL-UNNAMED",
    "-jar", "/opt/panako/panako.jar",
]


def command(name: str, *args: str, **settings: object) -> list[str]:
    """A Panako command line: `name`, the shared settings and these, then args."""
    config = {"STRATEGY": "panako", **settings}
    return [*JAVA, name, *(f"{key}={value}" for key, value in config.items()), *args]


def file_list(paths: list[str], folder: str) -> str:
    """A list file of `paths` for Panako, which splits its arguments on spaces
    and takes a `.txt` argument as a list of files, one a line."""
    fd, path = tempfile.mkstemp(suffix=".txt", dir=folder)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(paths) + "\n")
    return path


def parse_results(output: str):
    """The rows of `query` or `monitor` output that matched something."""
    for line in output.splitlines():
        parts = [p.strip() for p in line.split(";")]
        if len(parts) < 13 or not parts[0].isdigit() or parts[5] == "null":
            continue
        yield {
            "query": parts[2],
            "start": float(parts[3]),
            "stop": float(parts[4]),
            "file": parts[5],
            "id": int(parts[6]),
            "score": float(parts[9]),
            "time_factor": float(parts[10].rstrip("% ")),
        }


def query(path: str, timeout: int = 120):
    """Every match for the audio at `path`, best first."""
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(
            command("query", path, PANAKO_LMDB_FOLDER=LMDB_FOLDER, PANAKO_CACHE_FOLDER=scratch, PANAKO_CACHE_TO_FILE="FALSE"),
            capture_output=True, text=True, timeout=timeout, check=True, stdin=subprocess.DEVNULL,
        )
    return sorted(parse_results(result.stdout), key=lambda m: -m["score"])


def monitor(path: str, timeout: int = 900):
    """Panako's matches for each 25 s of `path`, overlapping by 5 s: yields its
    output a line at a time, as it gets through the chunks in order."""
    # Panako logs plenty: a file, as a pipe left unread would fill and stall it.
    with tempfile.TemporaryFile("w+") as log:
        process = subprocess.Popen(
            command("monitor", path, AVAILABLE_PROCESSORS=THREADS, PANAKO_LMDB_FOLDER=LMDB_FOLDER, PANAKO_CACHE_FOLDER=CACHE_FOLDER),
            stdout=subprocess.PIPE, stderr=log, stdin=subprocess.DEVNULL, text=True,
        )
        timer = threading.Timer(timeout, process.kill)
        timer.start()
        try:
            for line in process.stdout:
                yield line.rstrip("\n")
            if process.wait() != 0:
                if not timer.is_alive():
                    raise subprocess.TimeoutExpired("panako monitor", timeout)
                log.seek(0)
                raise subprocess.CalledProcessError(process.returncode, "panako monitor", stderr=log.read()[-2000:])
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
                process.wait()


def store(paths: list[str], scratch: str, timeout: int, **settings: object):
    """Stores `paths` with one thread, yielding each line Panako reports."""
    return _each_listed("store", paths, scratch, timeout, **settings)


def delete(paths: list[str], scratch: str, timeout: int, **settings: object):
    """Deletes `paths` from the index (needs patches/panako-delete.patch),
    yielding each line Panako reports."""
    return _each_listed("delete", paths, scratch, timeout, **settings)


def _each_listed(name: str, paths: list[str], scratch: str, timeout: int, **settings: object):
    listed = file_list(paths, scratch)
    process = subprocess.Popen(
        command(name, listed, AVAILABLE_PROCESSORS=1, **settings),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True,
    )
    try:
        for line in process.stdout:
            yield line.rstrip("\n")
        if process.wait(timeout=timeout) != 0:
            raise subprocess.CalledProcessError(process.returncode, f"panako {name}")
    finally:
        if process.poll() is None:
            process.kill()
        os.remove(listed)
