#!/bin/sh
# Builds Encore TV for Roku (roku/) into one zip, after BrighterScript checks it; with ROKU_IP and ROKU_PASS set, installs
# it on that Roku, which has to be in developer mode first (on its remote: Home 3 times, Up 2 times, Right, Left, Right,
# Left, Right; accept, set a password; the screen then shows its address). One home-made app per Roku: this replaces it.
#
#   sh tools/roku_package.sh                                    the zip only (its path is printed)
#   ROKU_IP=192.168.1.50 ROKU_PASS=... sh tools/roku_package.sh  and installed on that Roku
#   sh tools/roku_package.sh install                            installed, with ROKU_IP and ROKU_PASS read from
#                                                               ~/.config/encore/roku.env (ROKU_FILE; lines NAME=value)
#
# Needs BrighterScript (BSC, default ~/.local/share/encore-roku-tools/node_modules/.bin/bsc: npm install brighterscript
# there) and python3; curl to install.
set -eu
ROKU_FILE=${ROKU_FILE:-$HOME/.config/encore/roku.env}
if [ "${1:-}" = install ] && [ -r "$ROKU_FILE" ]; then
  # read, never run: only these two names are taken from it
  [ -n "${ROKU_IP:-}" ] || ROKU_IP=$(sed -n 's/^ROKU_IP=//p' "$ROKU_FILE" | head -1)
  [ -n "${ROKU_PASS:-}" ] || ROKU_PASS=$(sed -n 's/^ROKU_PASS=//p' "$ROKU_FILE" | head -1)
fi
if [ "${1:-}" = install ] && [ -z "${ROKU_IP:-}" ]; then echo "ROKU_IP: the Roku's address (or in $ROKU_FILE)" >&2; exit 2; fi
SRC=$(cd "$(dirname "$0")/.." && pwd)
BSC=${BSC:-$HOME/.local/share/encore-roku-tools/node_modules/.bin/bsc}
OUT=${OUT:-${TMPDIR:-/tmp}/EncoreTV-roku.zip}
cd "$SRC"
"$BSC" --rootDir roku --files manifest "source/**/*" "components/**/*" "images/**/*" --createPackage false --copyToStaging false \
  | grep -E "error|warning|Found" || true
if "$BSC" --rootDir roku --files manifest "source/**/*" "components/**/*" "images/**/*" --createPackage false --copyToStaging false \
  | grep -q " error "; then
  echo "BrighterScript found errors: not packaged." >&2
  exit 1
fi
rm -f "$OUT"
python3 - "$SRC/roku" "$OUT" <<'EOF'
import os, sys, zipfile
root, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for top in ("manifest", "source", "components", "images"):
        p = os.path.join(root, top)
        files = [p] if os.path.isfile(p) else [os.path.join(d, f) for d, _, fs in os.walk(p) for f in sorted(fs)]
        for f in files:
            z.write(f, os.path.relpath(f, root))
EOF
echo "Packaged: $OUT"
if [ -n "${ROKU_IP:-}" ]; then
  [ -n "${ROKU_PASS:-}" ] || { echo "ROKU_PASS: the developer mode password" >&2; exit 2; }
  # the password goes to curl on stdin, not on its command line (where any process list shows it)
  page=$(printf 'user = "rokudev:%s"\n' "$(printf '%s' "$ROKU_PASS" | sed 's/[\\"]/\\&/g')" \
    | curl -sS --max-time 120 --digest -K - -F mysubmit=Install -F "archive=@$OUT" "http://$ROKU_IP/plugin_install")
  msg=$(printf '%s' "$page" | grep -o "Install Success\|Identical to previous version\|Install Failure[^<]*" | head -1)
  echo "Roku at $ROKU_IP: ${msg:-no answer it understood (wrong password, or not in developer mode?)}"
fi
