#!/bin/sh
# Builds an Android app on this computer and publishes it for Encore servers to hand to devices: what CI did on
# GitHub, until a Forgejo runner does it. The app's own branch on origin (android-tv-apk or android-apk) gets the
# signed APK and its version.json (the What's new list: the first lines of commits touching the app's folder, or
# android-shared/, the player underneath both apps).
#
#   sh tools/publish_apk.sh tv [--dry-run]      Encore TV
#   sh tools/publish_apk.sh phone [--dry-run]   Encore (the music app)
#
# Run it from a clean checkout of a commit already on origin's main, after the checks are green. Needs JAVA_HOME
# (JDK 17) and ANDROID_HOME. The build number is one above the build published last (set ENCORE_BUILD to choose).
# Encore TV's key: ENCORE_TV_KEYSTORE and ENCORE_TV_KEYSTORE_PASSWORD, else ~/.config/encore/encoretv-release.jks
# with its password in encoretv-release.pass beside it. The phone app's: ENCORE_KEYSTORE and ENCORE_KEYSTORE_PASSWORD,
# else ~/.config/encore/encore-release-old.jks and its .pass: the key phones have now, committed until 2026-12-12 and
# public with the repo since, used until every phone has moved to the new one (encore-release.jks, made 2026-12-12;
# the owner: within a week or so). Then this default becomes encore-release.jks.
# --dry-run: build and show version.json, publish nothing.
set -eu
SRC=$(cd "$(dirname "$0")/.." && pwd)
cd "$SRC"
MAIN=ccr-24ed2358-dv4y3a

case "${1:-}" in
  tv) DIR=android-tv; BRANCH=android-tv-apk; APK=EncoreTV.apk; NAME="Encore TV for Android" ;;
  phone) DIR=android; BRANCH=android-apk; APK=Encore.apk; NAME="Encore for Android" ;;
  *) echo "usage: sh tools/publish_apk.sh tv|phone [--dry-run]" >&2; exit 2 ;;
esac
DRY=""
[ "${2:-}" = "--dry-run" ] && DRY=1

die() { echo "$*" >&2; exit 1; }
tool() { if [ -n "${JAVA_HOME:-}" ]; then echo "$JAVA_HOME/bin/$1"; else echo "$1"; fi; }

[ -z "$(git status --porcelain --untracked-files=no)" ] || die "Commit or put away your changes first: the build must be exactly a published commit."
git fetch -q origin "$MAIN" "$BRANCH" || die "Couldn't fetch from origin."
git merge-base --is-ancestor HEAD "origin/$MAIN" || die "Push this commit to origin's $MAIN first (later builds list what changed since it)."

LAST=$(git show "origin/$BRANCH:version.json" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["versionCode"])' 2>/dev/null || echo 0)
CODE=${ENCORE_BUILD:-$((LAST + 1))}
[ "$CODE" -gt "$LAST" ] || die "Build $CODE isn't above the published $LAST: devices wouldn't take it as an update."
SHA=$(git rev-parse --short=7 HEAD)

if [ "$DIR" = android-tv ]; then
  if [ -z "${ENCORE_TV_KEYSTORE:-}" ]; then
    ENCORE_TV_KEYSTORE="$HOME/.config/encore/encoretv-release.jks"
    PASSFILE="$HOME/.config/encore/encoretv-release.pass"
    [ -f "$PASSFILE" ] && ENCORE_TV_KEYSTORE_PASSWORD=$(tr -d '\r\n' < "$PASSFILE")
  fi
  { [ -f "$ENCORE_TV_KEYSTORE" ] && [ -n "${ENCORE_TV_KEYSTORE_PASSWORD:-}" ]; } || die "No Encore TV signing key (see the top of this script)."
  export ENCORE_TV_KEYSTORE ENCORE_TV_KEYSTORE_PASSWORD
  "$(tool keytool)" -list -keystore "$ENCORE_TV_KEYSTORE" -storepass:env ENCORE_TV_KEYSTORE_PASSWORD \
    -alias "${ENCORE_TV_KEY_ALIAS:-encoretv}" >/dev/null 2>&1 \
    || die "The signing key doesn't open with that password, or has no key named ${ENCORE_TV_KEY_ALIAS:-encoretv}."
fi

if [ "$DIR" = android ]; then
  if [ -z "${ENCORE_KEYSTORE:-}" ]; then
    ENCORE_KEYSTORE="$HOME/.config/encore/encore-release-old.jks"
    PASSFILE="$HOME/.config/encore/encore-release-old.pass"
    [ -f "$PASSFILE" ] && ENCORE_KEYSTORE_PASSWORD=$(tr -d '\r\n' < "$PASSFILE")
  fi
  { [ -f "$ENCORE_KEYSTORE" ] && [ -n "${ENCORE_KEYSTORE_PASSWORD:-}" ]; } || die "No Encore signing key (see the top of this script)."
  export ENCORE_KEYSTORE ENCORE_KEYSTORE_PASSWORD
  "$(tool keytool)" -list -keystore "$ENCORE_KEYSTORE" -storepass:env ENCORE_KEYSTORE_PASSWORD \
    -alias "${ENCORE_KEY_ALIAS:-encore}" >/dev/null 2>&1 \
    || die "The signing key doesn't open with that password, or has no key named ${ENCORE_KEY_ALIAS:-encore}."
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
rc=0
python3 tools/apk_changes.py --branch "$BRANCH" --paths "$DIR" android-shared --code "$CODE" --commit "$SHA" > "$WORK/version.json" || rc=$?
if [ "$rc" = 3 ]; then echo "Nothing of the app's own changed since build $LAST: nothing to publish."; exit 0; fi
[ "$rc" = 0 ] || die "Couldn't write version.json (tools/apk_changes.py exit $rc)."

echo "Building $NAME build $CODE ($SHA)…"
(cd "$DIR" && ENCORE_BUILD=$CODE ./gradlew --no-daemon --console=plain -q assembleRelease)
OUT="$DIR/app/build/outputs/apk/release/app-release.apk"
[ -f "$OUT" ] || die "No signed APK came out ($OUT)."

# the APK says what we meant: this build number, and the key it's signed with
BT=$(ls -d "${ANDROID_HOME:-$HOME/Android/Sdk}"/build-tools/* 2>/dev/null | sort -V | tail -n 1)
if [ -n "$BT" ] && [ -x "$BT/aapt2" ]; then
  GOT=$("$BT/aapt2" dump badging "$OUT" | sed -n "s/.*versionCode='\([0-9]*\)'.*/\1/p" | head -n 1)
  [ "$GOT" = "$CODE" ] || die "The APK is build $GOT, not $CODE."
  "$BT/apksigner" verify --print-certs "$OUT" | grep -m 1 "SHA-256" || die "The APK isn't signed."
fi

cp "$OUT" "$WORK/$APK"
cat "$WORK/version.json"
if [ -n "$DRY" ]; then echo "Dry run: nothing published. The APK: $OUT"; exit 0; fi

# on top of the published build (never a force-push: the branch keeps every build, about 10 MB each). Pushed from
# this checkout, so it goes with origin's own sign-in (yours here, the job's token in Forgejo Actions).
git -C "$WORK" init -q -b "$BRANCH"
if git rev-parse -q --verify "refs/remotes/origin/$BRANCH" >/dev/null; then
  git -C "$WORK" fetch -q "$SRC" "refs/remotes/origin/$BRANCH" && git -C "$WORK" reset -q --soft FETCH_HEAD
fi
git -C "$WORK" add "$APK" version.json
git -C "$WORK" -c user.name="$(git config user.name || echo Encore)" -c user.email="$(git config user.email || echo encore@localhost)" \
  commit -qm "$NAME build $CODE ($SHA)"
git fetch -q "$WORK" "$BRANCH"
git push -q origin "FETCH_HEAD:refs/heads/$BRANCH"
echo "Published $NAME build $CODE ($SHA) on $BRANCH. Encore servers hand it to devices at their next update check (hourly)."
