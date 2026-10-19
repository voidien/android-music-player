#!/bin/sh
# Makes Encore TV's release signing key (once). Every build must be signed with the same key,
# or devices can't install updates over the old app, so keep the .jks file somewhere safe.
#
#   sh tools/make_tv_key.sh            (needs keytool, from any Java JDK)
#
# Then add two repository secrets on GitHub (Settings → Secrets and variables → Actions):
#   ENCORE_TV_KEYSTORE_B64       the long line this prints
#   ENCORE_TV_KEYSTORE_PASSWORD  the password you typed
set -e
OUT="${1:-encoretv-release.jks}"
[ -e "$OUT" ] && { echo "$OUT already exists; not overwriting it."; exit 1; }
printf "Password for the key (6+ characters): "
stty -echo 2>/dev/null || true; read -r PW; stty echo 2>/dev/null || true; echo
keytool -genkeypair -v -keystore "$OUT" -alias encoretv -keyalg RSA -keysize 4096 -validity 36500 \
  -storepass "$PW" -keypass "$PW" -dname "CN=Encore TV" >/dev/null
chmod 600 "$OUT"
echo "Made $OUT. Secret ENCORE_TV_KEYSTORE_B64 is:"
base64 < "$OUT" | tr -d '\n'; echo
