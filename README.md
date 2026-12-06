# podnoms-fingerprint

Track identification for PodNoms: works out which tracks play in a DJ mix by
matching it against fingerprinted libraries of tracks. Built on
[Panako](https://github.com/JorenSix/Panako) (AGPL), whose fingerprints still
match when a track has been sped up or slowed down, as DJs do. The platform
only talks HTTP to it, so Panako's licence stays here.

One image, two jobs (`server/cli.py` is its entrypoint):

- **`serve`**: the sidecar beside podnoms-platform. It holds the index, answers
  Tune ID (what's playing at a point in an episode, by Panako or Shazam), makes
  whole tracklists, and loads uploaded prints files.
- **`prints`**: run by a DJ on their own music folder. It fingerprints on their
  machine and writes a prints file of fingerprints and tags only, never audio
  or file names, for an admin to upload on the platform's admin page (Tune ID tab).

## Making a prints file

The image is published as `ghcr.io/fergalmoran/podnoms-fingerprint`:

```sh
docker pull ghcr.io/fergalmoran/podnoms-fingerprint
docker run --rm --user "$(id -u):$(id -g)" \
  -v "/path/to/music:/music:ro" -v "$PWD:/out" \
  ghcr.io/fergalmoran/podnoms-fingerprint prints /music
```

Writes `podnoms-prints.tar.gz` (around 140 KB a track) and keeps each track's
prints in `.podnoms-prints/` beside it, so a second run only fingerprints new
files. `--processes N` sets how many files are fingerprinted at once (default:
all cores but two). The format is described in `server/prints.py`.

## Building

```sh
docker build -t podnoms-fingerprint .
```

The build fetches Panako at the commit `patches/` apply to (`PANAKO_COMMIT`).
`compose.yml` and the spike's scripts use the local `podnoms-fingerprint` build.
Pushing a `v*` tag publishes `ghcr.io/podnoms/podnoms-fingerprint`.

## The service

```sh
cp .env.example .env    # set FINGERPRINT_SECRET, as the platform's
docker compose up -d    # http://localhost:8090
```

The platform sets `FINGERPRINT_URL` and `FINGERPRINT_SECRET`. The service reads
episodes' audio and staged prints files from the platform's `MEDIA_DIR`, mounted
read-only at `/media`; it's only ever given paths inside it. Its endpoints are
listed in `server/app.py`. What it keeps, under `/data`:

- `dbs/panako_db`: Panako's index (LMDB). In development `spike/work/dbs` is
  mounted there, with the spike's test library already in it.
- `prints/<id>.tdb`: uploaded tracks' prints, kept so they can be re-indexed.
- `catalog.sqlite3`: uploaded tracks' tags by Panako's ID, and each upload.

Tune ID's engines (`server/tune.py`): **panako** queries the index with 40 s
around the point (about 2 s); **shazam** asks Shazam through ShazamIO, trying
the point, +10 s and +20 s until one matches. ShazamIO is unofficial, and Shazam
refuses lookups for a few minutes after a handful (answered as 503 `busy`).

Panako's quirks, worked round in `server/panako.py`: its file storage loses
prints with more than one thread, so prints are made by several single-threaded
processes; and a file named `<number>.tdb` is read as that track's cached prints,
which is how uploaded prints are indexed without their audio.

`panako <args>` runs Panako's own command line in the image.

## Spike

`spike/` is the experiment that chose Panako: `run.sh` runs the image's
`panako` command with a library and mixes mounted, `panako.sh` adds the
settings, and `tracklist.py` turns monitor output into a tracklist. Findings
are in `spike/NOTES.md`.

## Licence

Copyright (c) 2026 Fergal Moran. Licensed under the
[GNU Affero General Public License v3.0](LICENSE), the same licence as Panako,
which this repository vendors and ships in its image.
