# Panako, built from the vendored source (vendor/panako), with the HTTP service
# the platform calls and the `prints` command DJs run (server/cli.py).
# Gradle 7.2 (Panako's wrapper) needs a JDK no newer than 16 to run, so build on 11.
FROM eclipse-temurin:11-jdk AS build
WORKDIR /src
COPY vendor/panako/ ./
RUN ./gradlew --no-daemon -q shadowJar

FROM eclipse-temurin:17-jre
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg python3 python3-venv && rm -rf /var/lib/apt/lists/*
# ShazamIO, for Tune ID's Shazam engine (see server/shazam.py).
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir shazamio==0.9.0
COPY --from=build /src/build/libs/*.jar /opt/panako/
RUN ln -s /opt/panako/$(ls /opt/panako | grep -m1 'all\|panako') /opt/panako/panako.jar || true
COPY server/ /app/server/
# Panako resolves ~ from Java's user.home; the service gives its paths explicitly.
ENV JAVA_TOOL_OPTIONS="-Dfile.encoding=UTF8 -Duser.home=/data"
ENTRYPOINT ["/opt/venv/bin/python", "/app/server/cli.py"]
CMD ["serve"]
