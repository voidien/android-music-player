#!/bin/sh
# Fix data/ ownership, fetch the newest yt-dlp, then run as a normal user.
set -e
APP_UID=10001
run() {
  if [ "$(id -u)" = "0" ]; then
    setpriv --reuid="$APP_UID" --regid="$APP_UID" --clear-groups "$@"
  else
    "$@"
  fi
}
if [ "$(id -u)" = "0" ] && [ "$(stat -c %u /data)" != "$APP_UID" ]; then
  echo "fixing ownership of /data (one-time)..."
  chown -R "$APP_UID:$APP_UID" /data
fi
# YouTube changes often and yt-dlp keeps up within days, so start with the newest one.
# If there's no internet right now, the last downloaded (or built-in) version is used.
if [ "${YTDLP_AUTO_UPDATE:-1}" = "1" ]; then
  echo "checking for newer yt-dlp / ytmusicapi..."
  run sh -c 'mkdir -p /data/.tmp && rm -rf /data/.pylib.new &&
    TMPDIR=/data/.tmp timeout 180 python -m pip install --quiet --disable-pip-version-check --no-deps \
      --upgrade --target /data/.pylib.new yt-dlp yt-dlp-ejs ytmusicapi >/dev/null 2>&1 &&
    rm -rf /data/.pylib && mv /data/.pylib.new /data/.pylib' \
    && echo "yt-dlp and ytmusicapi are up to date" || echo "couldn't update right now; using the versions we have"
fi
if [ "$(id -u)" = "0" ]; then
  exec setpriv --reuid="$APP_UID" --regid="$APP_UID" --clear-groups python /app/server/app.py
fi
exec python /app/server/app.py
