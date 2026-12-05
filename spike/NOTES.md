# Spike findings (2026-12-04)

Panako 2.1 (`STRATEGY=panako`), built from upstream master (f1248f7) in
Docker on eclipse-temurin, 16-core / 62 GB machine.

## Library: a house music folder of about 2,600 tracks

- 2,581 files listed (MP3s and some WAVs); Panako stored 2,576.
- **Fingerprinting:** about 120× real time per track on one thread. With
  `AVAILABLE_PROCESSORS=12` the whole library took **26 minutes**.
- **Size:** LMDB index 1.3 GB, plus 1.1 GB of per-track cache files
  (`panako_cache/*.tdb`), so about 0.5 MB of index per track. 32 prints
  per second of audio on average.
- The multi-threaded `store` process stayed up idle after finishing and had
  to be stopped. With one thread it exits normally.

## Mix 1: a 59-minute house mix (320 kbps MP3)

`monitor` (25 s chunks, 5 s overlap) took **46 seconds**, including JVM
start-up. After `tracklist.py` it named 10 tracks, at tempos from −6.0% to
+1.2%, one of them matched by two files of the same recording. Three gaps
(about 4, 9 and 2 minutes) had no match, probably tracks that weren't in
the library.

## What it tells us

- **Tempo:** pitched tracks match at −1.2% to −6%, well inside Panako's
  ±20% window. That's the reason for choosing it over Chromaprint/Olaf.
- **Noise vs matches:** real matches score 60–580. Chance matches score
  6–20 and appear one chunk at a time. Rule used: drop scores under 40,
  keep a track if it matches in 2+ chunks or once at 150+.
- **Blends:** a track can drop out for a few chunks while it's mixed or
  filtered. Joining a track's runs across gaps of up to 3 minutes put
  them back together.
- **Duplicates:** two files of the same recording both match. The library
  needs deduplicating (Panako has `same` and `deduplication`), or entries
  whose matches line up should be merged.
- **Coverage:** about 60% of the mix's chunks matched something.

## Moving fingerprints between machines (for the local tool)

- `PANAKO_STORAGE=FILE` writes each track's fingerprints to a plain-text
  `.tdb` file (hash, track id, t1, f1) plus a `_meta_data.txt`. They can be
  made anywhere and copied. File storage loses prints with more than one
  thread (a `HashMap` shared between threads), so make them single-threaded.
- Track ids are a hash of the middle of the file's **contents**
  (`FileUtils.getIdentifier`), so the same file gets the same id anywhere.
- A file named `<number>.<ext>` is taken to be track `<number>`, and with
  `PANAKO_USE_CACHED_PRINTS` Panako reads `<number>.tdb` from the cache
  folder instead of decoding audio. So `store`-ing the `.tdb` files themselves
  imports them, with no Java of our own (`panako load` only bulk-loads
  Olaf's storage).
- Settings must match exactly on every machine (sample rate, bands, time
  resolution), so the local tool has to be the same build with the same
  config.

## Build notes

- Upstream's `resources/scripts/Dockerfile` no longer builds: Debian
  bullseye's package servers have moved. The `Dockerfile` here builds the
  vendored source on JDK 11, because the Gradle 7.2 wrapper can't run on
  newer JDKs, then runs it on a JRE 17.
- `~` in Panako's paths comes from Java's `user.home`, not `$HOME`. Give
  database paths explicitly.
- The default `STRATEGY` is Olaf, which isn't tempo-robust. Always pass
  `STRATEGY=panako`.

## Mix 2: an 82-minute deep house mix (its `.mka` master)

`monitor` took **53 seconds** on the master itself, the file the real
feature would read. It found 13 tracks, at tempos from −6.2% to +5.3%.
Three gaps of 2–6 minutes had no match. Three single matches were dropped
but looked real (scores 86, 121 and 90), two of them the same track 3:40
apart. That suggests keeping a single chunk from about 80, and joining runs
across up to 4 minutes. Needs more mixes to settle.

The files' tags give proper names where filenames don't (a file named
`841473_Eh_Oh_Um_Original_Mix` is tagged with its artist, title and label),
so results should be shown from tags (ffprobe) and fall back to the filename.

## Later: Tune ID at a point (2026-12-05)

Querying 40 s around a point in a mix (`query`, about 2 s with JVM start-up)
matched far more surely than 25 s: real matches scored 78–901, noise 6–16.
