#!/usr/bin/env bash
# Builds the WebAssembly the browser fingerprints with, inside the
# emscripten/emsdk image (the Dockerfile's `web-wasm` stage, or build.sh):
#   gaborator.mjs/.wasm  Gaborator (as JGaborator builds it), for Panako's spectrum
#   decoder.mjs/.wasm    ffmpeg's audio demuxers and decoders and libswresample,
#                        the sidecar's version, LGPL only (no --enable-gpl)
# Sources are fetched at pinned versions into $CACHE (kept between builds).
#   build-wasm.sh <output folder>
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
out="$(mkdir -p "$1" && cd "$1" && pwd)"
cache="${CACHE:-$here/.cache}"
mkdir -p "$cache"

FFMPEG_VERSION=8.0.1
FFMPEG_SHA256=05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41
JGABORATOR_COMMIT=196ecb11d622987ec1894e400b31080f978b8cae

ffmpeg="$cache/ffmpeg-$FFMPEG_VERSION"
if [ ! -d "$ffmpeg" ]; then
  curl -fsSL -o "$cache/ffmpeg.tar.xz" "https://ffmpeg.org/releases/ffmpeg-$FFMPEG_VERSION.tar.xz"
  echo "$FFMPEG_SHA256  $cache/ffmpeg.tar.xz" | sha256sum -c -
  tar xf "$cache/ffmpeg.tar.xz" -C "$cache" && rm "$cache/ffmpeg.tar.xz"
fi
jgaborator="$cache/jgaborator-$JGABORATOR_COMMIT"
if [ ! -d "$jgaborator" ]; then
  curl -fsSL -o "$cache/jgaborator.tar.gz" "https://github.com/JorenSix/JGaborator/archive/$JGABORATOR_COMMIT.tar.gz"
  tar xzf "$cache/jgaborator.tar.gz" -C "$cache" && rm "$cache/jgaborator.tar.gz"
  mv "$cache/JGaborator-$JGABORATOR_COMMIT" "$jgaborator"
fi

# Gaborator with PFFFT, -O3 -ffast-math, as JGaborator builds its libraries.
g="$jgaborator/gaborator"
flags="-O3 -ffast-math -msimd128 -msse -DGABORATOR_USE_PFFFT -I$g -I$g/pffft -I$g/gaborator-1.7"
emcc $flags -c "$g/pffft/pffft.c" -o "$cache/pffft.o"
emcc -O3 -ffast-math -DFFTPACK_DOUBLE_PRECISION -c "$g/pffft/fftpack.c" -o "$cache/fftpack.o"
em++ -std=c++11 $flags "$here/gaborator/wasm-gaborator.cc" "$cache/pffft.o" "$cache/fftpack.o" -o "$out/gaborator.mjs" \
  -sMODULARIZE -sEXPORT_ES6 -sENVIRONMENT=web,worker,node -sALLOW_MEMORY_GROWTH \
  -sEXPORTED_RUNTIME_METHODS=HEAPF32 -sEXPORT_NAME=createGaborator

# ffmpeg: audio only, nothing that reaches outside the page.
build="$cache/ffmpeg-build-$FFMPEG_VERSION"
if [ ! -f "$build/libswresample/libswresample.a" ]; then
  mkdir -p "$build" && cd "$build"
  emconfigure "$ffmpeg/configure" --target-os=none --arch=x86_32 --enable-cross-compile \
    --cc=emcc --cxx=em++ --ar=emar --ranlib=emranlib --nm=emnm \
    --disable-x86asm --disable-inline-asm --disable-stripping --disable-programs --disable-doc \
    --disable-debug --disable-runtime-cpudetect --disable-autodetect --disable-network \
    --disable-pthreads --disable-w32threads --disable-os2threads \
    --disable-everything --disable-avdevice --disable-avfilter --disable-swscale \
    --enable-avcodec --enable-avformat --enable-swresample \
    --enable-demuxer=mp3,mov,flac,wav,aiff,ogg,asf,aac,w64 \
    --enable-decoder=mp3float,mp3,aac,aac_fixed,flac,alac,vorbis,opus,wmav1,wmav2,wmapro,wmalossless,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f32be,pcm_f64le,pcm_f64be,pcm_u8,pcm_s8 \
    --enable-parser=mpegaudio,aac,flac,vorbis,opus \
    --extra-cflags="-O3" >/dev/null
  emmake make -j"$(nproc)" >/dev/null 2>&1
fi
cd "$build"
emcc -O3 -I. -I"$ffmpeg" "$here/decoder/pn-decode.c" \
  libavformat/libavformat.a libavcodec/libavcodec.a libswresample/libswresample.a libavutil/libavutil.a \
  -o "$out/decoder.mjs" -sMODULARIZE -sEXPORT_ES6 -sENVIRONMENT=web,worker,node \
  -sALLOW_MEMORY_GROWTH -sINITIAL_MEMORY=64MB -sSTACK_SIZE=1MB -sMAXIMUM_MEMORY=4GB \
  -sEXPORTED_RUNTIME_METHODS=HEAP16,HEAPU8,UTF8ToString -sEXPORT_NAME=createDecoder
