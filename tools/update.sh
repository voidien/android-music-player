#!/bin/sh
# Update Encore from GitHub, into the folder Docker actually runs it from.
#
#   sh /path/to/encore-src/tools/update.sh            (finds the running Encore by itself)
#   sh /path/to/encore-src/tools/update.sh /my/encore (or say where it is)
set -e
SRC=$(cd "$(dirname "$0")/.." && pwd)

# 1. newest code
echo "== getting the newest Encore from GitHub"
git -C "$SRC" pull --ff-only

# 2. where does Docker run Encore from? (compose records it on the container)
TARGET="$1"
if [ -z "$TARGET" ]; then
  TARGET=$(docker inspect encore --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' 2>/dev/null || true)
fi
if [ -z "$TARGET" ] || [ ! -f "$TARGET/docker-compose.yml" ]; then
  echo "Couldn't find the running Encore. Run again with its folder, e.g.:"
  echo "  sh $SRC/tools/update.sh /home/you/encore"
  exit 1
fi
echo "== Encore runs from: $TARGET"

# 3. install the new files there (profiles, songs and .env are never touched)
python3 "$SRC/dist/install_encore.py" "$TARGET" --force > /dev/null
echo "== files updated"

# 3b. the newest Android app, which phones download from Encore (GitHub Actions keeps it on the android-apk branch)
if git -C "$SRC" fetch -q origin android-apk 2>/dev/null; then
  mkdir -p "$TARGET/data/android"
  git -C "$SRC" show origin/android-apk:Encore.apk > "$TARGET/data/android/Encore.apk.new"
  git -C "$SRC" show origin/android-apk:version.json > "$TARGET/data/android/version.json.new"
  mv "$TARGET/data/android/Encore.apk.new" "$TARGET/data/android/Encore.apk"
  mv "$TARGET/data/android/version.json.new" "$TARGET/data/android/version.json"
  chmod 644 "$TARGET/data/android/Encore.apk" "$TARGET/data/android/version.json"
  echo "== Android app: $(sed -n 's/.*"versionName": *"\([^"]*\)".*/\1/p' "$TARGET/data/android/version.json") ready for phones"
else
  echo "== (no Android app build on GitHub yet)"
fi

# 3c. the same for the Encore TV app (GitHub Actions keeps it on the android-tv-apk branch)
if git -C "$SRC" fetch -q origin android-tv-apk 2>/dev/null; then
  mkdir -p "$TARGET/data/android-tv"
  git -C "$SRC" show origin/android-tv-apk:EncoreTV.apk > "$TARGET/data/android-tv/EncoreTV.apk.new"
  git -C "$SRC" show origin/android-tv-apk:version.json > "$TARGET/data/android-tv/version.json.new"
  mv "$TARGET/data/android-tv/EncoreTV.apk.new" "$TARGET/data/android-tv/EncoreTV.apk"
  mv "$TARGET/data/android-tv/version.json.new" "$TARGET/data/android-tv/version.json"
  chmod 644 "$TARGET/data/android-tv/EncoreTV.apk" "$TARGET/data/android-tv/version.json"
  echo "== Encore TV app: $(sed -n 's/.*"versionName": *"\([^"]*\)".*/\1/p' "$TARGET/data/android-tv/version.json") ready"
else
  echo "== (no Encore TV app build on GitHub yet)"
fi

# 4. rebuild and restart Encore (re-attached to the current Tailscale container)
cd "$TARGET"
# (a backup machine waiting on standby, tools/failover in Encore: build the new version, ready, but don't start
# it: the failover watcher starts the apps if this machine takes over)
if [ "$(cat "${FAILOVER_STATE:-/srv/encore-failover}/role" 2>/dev/null)" = standby ]; then
  docker compose build
  echo "== standby backup: Encore $(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$SRC/server/app.py") is built and ready (not started)"
  exit 0
fi
docker compose up -d --build --force-recreate encore tailscale-tv

# 5. check
WANT=$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$SRC/server/app.py")
sleep 3
HAVE=$(docker compose exec -T encore sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' /app/server/app.py 2>/dev/null || true)
if [ "$WANT" = "$HAVE" ]; then
  echo "== done: Encore $HAVE is running. The app on your phone updates itself."
else
  echo "!! expected Encore $WANT but the container reports '${HAVE:-nothing}'."
  echo "   Send the output of:  docker compose ps  and  docker compose logs --tail 40 encore"
  exit 1
fi
