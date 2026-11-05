#!/bin/sh
# Keep Encore up to date by itself. Run every hour by the encore-update timer, and right away
# when an admin taps "Update now" (set both up once with: sudo sh tools/install-auto-update.sh).
#
# Does nothing unless the code's home (git remote origin) has something new. A new Android app is handed to phones right
# away; new server code waits until nobody is listening (unless an admin asked), then runs
# tools/update.sh. What it did:  journalctl -u encore-update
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

# what the admin page shows (Manage profiles & server → Update Encore)
status() {
  printf '{"at": %s, "state": "%s", "message": "%s"}\n' "$(date +%s)" "$1" "$2" > "$TARGET/data/update-status.json.new"
  chmod 644 "$TARGET/data/update-status.json.new"
  mv "$TARGET/data/update-status.json.new" "$TARGET/data/update-status.json"
  echo "$2"
}

# an admin tapped "Update now"
ASKED=""
if [ -f "$TARGET/data/update-request" ]; then
  ASKED=1
  rm -f "$TARGET/data/update-request"
  status checking "Checking for updates (an admin asked)…" > /dev/null
fi

BRANCH=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)
if ! git -C "$SRC" fetch -q origin "$BRANCH"; then
  status error "Couldn't reach Encore's code from the server (git fetch failed)."
  exit 1
fi
NEW_CODE=$(git -C "$SRC" rev-list --count "HEAD..origin/$BRANCH")
VERSION=$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$SRC/server/app.py")
# the code here can be newer than what's running (pulled by hand, or an install that didn't
# finish): then it still needs installing, even with nothing new upstream
RUNNING=$(docker exec encore sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' /app/server/app.py 2>/dev/null || true)
STALE=""
if [ "$NEW_CODE" = 0 ] && [ -n "$RUNNING" ] && [ "$RUNNING" != "$VERSION" ]; then
  STALE=1
  echo "Encore $RUNNING is running but $VERSION is here; installing it."
fi

# the Android app: new builds go to phones without restarting anything
version_of() { sed -n 's/.*"versionCode": *\([0-9]*\).*/\1/p'; }
APP_NOTE=""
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
    APP_NOTE=" Android app build $WANT_APK is ready for phones."
    echo "Android app build $WANT_APK is ready for phones."
  fi
fi
# the same for the Encore TV app
if git -C "$SRC" fetch -q origin android-tv-apk 2>/dev/null; then
  WANT_TV=$(git -C "$SRC" show origin/android-tv-apk:version.json | version_of)
  HAVE_TV=""
  [ -f "$TARGET/data/android-tv/version.json" ] && HAVE_TV=$(version_of < "$TARGET/data/android-tv/version.json")
  if [ "$NEW_CODE" = 0 ] && [ -n "$WANT_TV" ] && [ "$WANT_TV" != "$HAVE_TV" ]; then
    mkdir -p "$TARGET/data/android-tv"
    git -C "$SRC" show origin/android-tv-apk:EncoreTV.apk > "$TARGET/data/android-tv/EncoreTV.apk.new"
    git -C "$SRC" show origin/android-tv-apk:version.json > "$TARGET/data/android-tv/version.json.new"
    mv "$TARGET/data/android-tv/EncoreTV.apk.new" "$TARGET/data/android-tv/EncoreTV.apk"
    mv "$TARGET/data/android-tv/version.json.new" "$TARGET/data/android-tv/version.json"
    chmod 644 "$TARGET/data/android-tv/EncoreTV.apk" "$TARGET/data/android-tv/version.json"
    APP_NOTE="$APP_NOTE Encore TV app build $WANT_TV is ready."
    echo "Encore TV app build $WANT_TV is ready."
  fi
fi

if [ "$NEW_CODE" = 0 ] && [ -z "$STALE" ]; then
  status ok "Up to date (Encore $VERSION).$APP_NOTE"
  exit 0
fi

# what the new version brings (its server/changes.json): Account → App & updates shows it before it's installed
if [ "$NEW_CODE" != 0 ]; then
  if git -C "$SRC" show "origin/$BRANCH:server/changes.json" > "$TARGET/data/update-changes.json.new" 2>/dev/null; then
    chmod 644 "$TARGET/data/update-changes.json.new"
    mv "$TARGET/data/update-changes.json.new" "$TARGET/data/update-changes.json"
  else
    rm -f "$TARGET/data/update-changes.json.new"
  fi
fi

# new server code: only while nobody's listening, unless an admin asked (checked again next hour)
if [ -z "$ASKED" ]; then
  BUSY=$(docker exec encore python3 -c '
import json, urllib.request
print(json.load(urllib.request.urlopen("http://127.0.0.1:8080/healthz", timeout=5)).get("busy", ""))' 2>/dev/null || echo "not answering")
  if [ -n "$BUSY" ] && [ "$BUSY" != "not answering" ]; then
    status waiting "A new version is waiting; updating when Encore is free (now: $BUSY)."
    exit 0
  fi
fi

if [ -n "$STALE" ]; then
  status updating "Installing Encore $VERSION (running: $RUNNING)… Encore restarts in a minute or two." > /dev/null
else
  status updating "Updating: $NEW_CODE new change(s)… Encore restarts in a minute or two." > /dev/null
  echo "$NEW_CODE new change(s) upstream; updating."
fi
if sh "$SRC/tools/update.sh" "$TARGET"; then
  status ok "Updated to Encore $(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$SRC/server/app.py")."
else
  status error "The update failed. On the server: journalctl -u encore-update"
  exit 1
fi
