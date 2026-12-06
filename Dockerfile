# Panako, built from its source at a pinned commit, with the HTTP service
# the platform calls, the `prints` command (server/cli.py), and the browser's
# fingerprinter the platform's page loads from it (web/).
# Gradle 7.2 (Panako's wrapper) needs a JDK no newer than 16 to run, so build on 11.
FROM eclipse-temurin:11-jdk AS build
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends git patch && rm -rf /var/lib/apt/lists/*
# The commit patches/ apply to.
ARG PANAKO_COMMIT=f1248f7a35a06af449f02f7df33c4cfdc1aeedc1
RUN git init -q . && git remote add origin https://github.com/JorenSix/Panako.git \
  && git fetch -q --depth 1 origin "$PANAKO_COMMIT" && git checkout -q FETCH_HEAD
# Fixes to Panako (patches/): `delete` skipped exactly the files it had, and
# then deleted no fingerprints (it read the store queue).
COPY patches/ /patches/
RUN for p in /patches/*.patch; do patch -p1 < "$p"; done
RUN ./gradlew --no-daemon -q shadowJar

# The browser's fingerprinter (web/): Gaborator and ffmpeg in WebAssembly,
# then the worker bundled, served at /web for the platform's page.
FROM emscripten/emsdk:3.1.74 AS web-wasm
WORKDIR /web
COPY web/build-wasm.sh ./
COPY web/gaborator/ gaborator/
COPY web/decoder/ decoder/
RUN CACHE=/tmp/cache bash build-wasm.sh /web/dist/wasm

FROM oven/bun:1.3 AS web
WORKDIR /web
COPY web/package.json web/tsconfig.json ./
COPY web/src/ src/
RUN bun build src/worker.ts --outdir dist --entry-naming "[name].[ext]" --target browser --format esm --minify --sourcemap=linked
COPY --from=web-wasm /web/dist/wasm dist/wasm

FROM eclipse-temurin:17-jre
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg python3 python3-venv && rm -rf /var/lib/apt/lists/*
# ShazamIO, for Tune ID's Shazam engine (see server/shazam.py).
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir shazamio==0.9.0
COPY --from=build /src/build/libs/*.jar /opt/panako/
RUN ln -s /opt/panako/$(ls /opt/panako | grep -m1 'all\|panako') /opt/panako/panako.jar || true
COPY server/ /app/server/
COPY --from=web /web/dist/ /app/web/
# Panako resolves ~ from Java's user.home; the service gives its paths explicitly.
ENV JAVA_TOOL_OPTIONS="-Dfile.encoding=UTF8 -Duser.home=/data"
ENTRYPOINT ["/opt/venv/bin/python", "/app/server/cli.py"]
CMD ["serve"]
