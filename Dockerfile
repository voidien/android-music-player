FROM python:3.12-slim
# ffmpeg: converts/tags downloads. deno: the JavaScript runtime yt-dlp needs for YouTube.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "ytmusicapi==1.12.3" "yt-dlp[default]==2026.8.19" "deno==2.9.7" \
 && useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin encore
WORKDIR /app
COPY --chown=root:root server ./server
COPY --chown=root:root web ./web
COPY --chown=root:root web-shared ./web-shared
COPY --chown=root:root web-tv ./web-tv
# (Encore's licence and credits, which come with its source: Account → Source code, /api/source)
COPY --chown=root:root LICENSE NOTICE README.md ./
COPY --chown=root:root entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh
# a newer yt-dlp downloaded at runtime goes in /data/.pylib and wins over the built-in one
ENV DATA_DIR=/data PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PYLIB_DIR=/data/.pylib PYTHONPATH=/data/.pylib HOME=/tmp \
    DENO_DIR=/data/.cache/deno YTDLP_CACHE=/data/.cache/yt-dlp PIP_NO_CACHE_DIR=1
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"
ENTRYPOINT ["/entrypoint.sh"]
