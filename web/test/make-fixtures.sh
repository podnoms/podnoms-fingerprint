#!/usr/bin/env bash
# Makes the tests' fixtures with the sidecar's image (its ffmpeg and Panako):
# a 10 s synthetic piece (so nothing here is anyone's music) in each format
# the browser takes, and Java Panako's prints of each, from the image's own
# `prints` command (java/<id>.tdb, java/manifest.json). Run it again after changing Panako or its settings.
#   test/make-fixtures.sh [image]
set -euo pipefail
image="${1:-podnoms-fingerprint}"
out="$(cd "$(dirname "$0")" && pwd)/fixtures"
mkdir -p "$out"
docker run --rm -u "$(id -u):$(id -g)" -v "$out:/out" --entrypoint bash "$image" -c '
  set -e
  mkdir -p /tmp/music /tmp/prints
  # Chords that change every 2.5 s over a beat and some noise: enough
  # structure for Panako to find event points all the way through.
  ffmpeg -y -v error -f lavfi -i "aevalsrc=0.25*sin(2*PI*(220+55*floor(t/2.5))*t)+0.18*sin(2*PI*(330+82*floor(t/2.5))*t)+0.12*sin(2*PI*(523+30*(floor(t/1.25)-3*floor(t/3.75)))*t)+0.3*sin(2*PI*60*t)*exp(-12*(t-0.5*floor(2*t))):s=22050:d=10" \
    -f lavfi -i "anoisesrc=c=pink:a=0.04:d=10:r=22050:seed=7" -filter_complex "[0][1]amix=inputs=2:normalize=0,aformat=channel_layouts=stereo" \
    -metadata artist="Fixture Artist" -metadata title="Fixture & Title" -metadata publisher="Fixture Label" -c:a flac /tmp/music/piece.flac
  cp /tmp/music/piece.flac /out/piece.flac
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a libmp3lame -b:a 192k -id3v2_version 3 /out/piece.mp3
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a alac /out/piece-alac.m4a
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a aac -b:a 160k /out/piece-aac.m4a
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a pcm_s16be -write_id3v2 1 /out/piece.aiff
  ffmpeg -y -v error -i /tmp/music/piece.flac -ac 1 -c:a pcm_s24le /out/piece.wav
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a libvorbis -q:a 5 /out/piece.ogg
  ffmpeg -y -v error -i /tmp/music/piece.flac -c:a wmav2 -b:a 128k /out/piece.wma
  # What Panako decodes the FLAC to, for testing the port apart from the decoder.
  ffmpeg -y -v error -i /tmp/music/piece.flac -vn -ar 16000 -ac 1 -sample_fmt s16 -f s16le /out/piece.s16
  cp /out/piece* /tmp/music/ && rm /tmp/music/piece.s16
  /opt/venv/bin/python /app/server/cli.py prints /tmp/music /tmp/prints/p.tar.gz >/dev/null
  tar xzf /tmp/prints/p.tar.gz -C /tmp/prints
  mkdir -p /out/java
  cp /tmp/prints/manifest.json /tmp/prints/prints/*.tdb /out/java/
'
ls -la "$out"
