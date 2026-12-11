#!/bin/bash
# tools/setup-checks.sh: what tools/ci-full.sh needs, on a fresh clone or another PC (the owner, 2026-12-10: the
# repo is cloned on more than one PC, and the tools lived only on the first). Safe to run again: it installs only
# what's missing or at the wrong version, and says what it did. tools/ci-full.sh runs it by itself first.
# - Python: a venv at ~/.local/share/encore-venv (it sees the system's packages too) with what CI and the server's
#   Docker image pin: ytmusicapi, yt-dlp, pytest, pyflakes, cryptography (only the passkey tests use it).
# - Node: Playwright at ~/.local/share/encore-node (1.65.2: older ones break the bridge test, and 1.56 hangs unpacking its Chromium under Node 26; AGENTS.md) and its Chromium.
# - Not installed here (system packages, need sudo): python3, node/npm, ffmpeg/ffprobe; it says if one is missing.
set -euo pipefail
VENV=$HOME/.local/share/encore-venv
NODE=$HOME/.local/share/encore-node
PY_PKGS=("ytmusicapi==1.12.3" "yt-dlp==2026.8.19" pytest pyflakes cryptography)   # (as .github/workflows/checks.yml)
PW=1.65.2

missing=()
for t in python3 node npm ffmpeg ffprobe; do command -v "$t" >/dev/null || missing+=("$t"); done
if [ ${#missing[@]} -gt 0 ]; then
  echo "setup-checks: install these first (system packages): ${missing[*]}"
  exit 1
fi

# Python: made again if it's broken (the system's Python updated under it, say)
if ! "$VENV/bin/python3" -c "import sys" >/dev/null 2>&1; then
  echo "setup-checks: making the Python venv ($VENV)"
  rm -rf -- "$HOME/.local/share/encore-venv"
  python3 -m venv --system-site-packages "$VENV"
fi
if ! "$VENV/bin/python3" - "${PY_PKGS[@]}" <<'PY' >/dev/null 2>&1
import sys
from importlib.metadata import version
for p in sys.argv[1:]:
    name, _, want = p.partition("==")
    have = version(name)
    if want and have != want:
        sys.exit(1)
PY
then
  echo "setup-checks: installing ${PY_PKGS[*]}"
  "$VENV/bin/pip" install -q --disable-pip-version-check "${PY_PKGS[@]}"
fi

# Node: Playwright at the version the tests want, then its Chromium (quick when it's there already)
have=$(node -p "try { require('$NODE/node_modules/playwright/package.json').version } catch { '' }")
if [ "$have" != "$PW" ]; then
  echo "setup-checks: installing Playwright $PW ($NODE)"
  mkdir -p "$NODE"
  [ -f "$NODE/package.json" ] || echo '{"private": true}' > "$NODE/package.json"
  (cd "$NODE" && npm install --silent --no-audit --no-fund "playwright@$PW")
fi
# (a download can stall without an error: 2026-12-10 one sat at 10 MB for half an hour. Each try has a time limit,
# and it's tried 3 times; quick when it's there already)
launches() { (cd "$NODE" && timeout 60 node -e "require('playwright').chromium.launch().then((b) => b.close())") >/dev/null 2>&1; }
if ! launches; then
  for try in 1 2 3; do
    echo "setup-checks: downloading Playwright's Chromium (try $try of 3)"
    (cd "$NODE" && timeout 900 npx --no-install playwright install chromium >/dev/null 2>&1) && launches && break
    [ "$try" = 3 ] && {
      echo "setup-checks: Chromium for Playwright didn't install or won't start (a slow network, or its system libraries: sudo npx playwright@$PW install-deps chromium)"
      exit 1
    }
  done
fi
echo "setup-checks: ready (Python $("$VENV/bin/python3" -c 'import sys; print(sys.version.split()[0])'), Playwright $PW)"
