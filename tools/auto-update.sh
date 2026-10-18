#!/bin/sh
# Keep Encore up to date by itself. Run every hour by the encore-update timer
# (set it up once with: sudo sh tools/install-auto-update.sh).
#
# Does nothing unless GitHub has something new. A new Android app is handed to phones right
# away; new server code waits until nobody is listening, then runs tools/update.sh.
# What it did:  journalctl -u encore-update
set -e
SRC=$(cd "$(dirname "$0")/.." && pwd)

# never two at once
exec 9>/tmp/encore-auto-update.lock
flock -n 9 || exit 0

TARGET=$(docker inspect encore --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' 2>/dev/null || true)
if [ -z "$TARGET" ] || [ ! -f "$TARGET/docker-compose.yml" ]; then
  echo "Encore isn't running (no 'encore' container); nothing to update."
  exit 0
fi

BRANCH=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)
git -C "$SRC" fetch -q origin "$BRANCH"
NEW_CODE=$(git -C "$SRC" rev-list --count "HEAD..origin/$BRANCH")

# the Android app: new builds go to phones without restarting anything
version_of() { sed -n 's/.*"versionCode": *\([0-9]*\).*/\1/p'; }
if git -C "$SRC" fetch -q origin android-apk 2>/dev/null; then
  WANT_APK=$(git -C "$SRC" show origin/android-apk:version.json | version_of)
  HAVE_APK=""
  [ -f "$TARGET/data/android/version.json" ] && HAVE_APK=$(version_of < "$TARGET/data/android/version.json")
  if [ "$NEW_CODE" = 0 ] && [ -n "$WANT_APK" ] && [ "$WANT_APK" != "$HAVE_APK" ]; then
    mkdir -p "$TARGET/data/android"
    git -C "$SRC" show origin/android-apk:Encore.apk > "$TARGET/data/android/Encore.apk.new"
    git -C "$SRC" show origin/android-apk:version.json > "$TARGET/data/android/version.json.new"
    mv "$TARGET/data/android/Encore.apk.new" "$TARGET/data/android/Encore.apk"
    mv "$TARGET/data/android/version.json.new" "$TARGET/data/android/version.json"
    chmod 644 "$TARGET/data/android/Encore.apk" "$TARGET/data/android/version.json"
    echo "Android app build $WANT_APK is ready for phones."
  fi
fi

[ "$NEW_CODE" = 0 ] && exit 0

# new server code: only while nobody's listening (checked again next hour otherwise)
BUSY=$(docker exec encore python3 -c '
import json, urllib.request
print(json.load(urllib.request.urlopen("http://127.0.0.1:8080/healthz", timeout=5)).get("busy", ""))' 2>/dev/null || echo "not answering")
if [ -n "$BUSY" ] && [ "$BUSY" != "not answering" ]; then
  echo "$NEW_CODE new change(s) on GitHub; waiting, Encore is busy ($BUSY)."
  exit 0
fi

echo "$NEW_CODE new change(s) on GitHub; updating."
sh "$SRC/tools/update.sh" "$TARGET"
