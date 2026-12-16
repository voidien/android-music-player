#!/bin/bash
# tools/ci-full.sh [tag]: every check before a push, in one run (docs/handover.md, "Local checks before a push"):
# pyflakes, pytest, the Python suites, the node tests, then Encore TV's page test. Ends "CYCLE GREEN" or "CYCLE FAILED".
#
# It watches the PC's memory, so it's never the run that gets stopped for it (the owner's pick, 2026-11-07):
# - each suite starts only when there's room for it (ENCORE_CI_NEED_GB, 6 by default; 2 for the small ones), and
#   says "waiting for memory" meanwhile (up to an hour);
# - while a suite runs, if free memory drops under ENCORE_CI_LOW_GB (5: Claude Code stops a whole background run when the PC gets critically short, before 3 GB), that suite is stopped, which gives its
#   memory back, and run again once there's room (up to 3 times). A suite that fails for itself is run once more alone
#   (a flaky check says so) before the run fails.
# Logs: $ENCORE_CI_LOGS/<tag>/ (default /tmp/encore-ci/<tag>). Run it from anywhere: it checks the tree it's in, or
# ROOT=<a worktree>.
set -u
ROOT=${ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
TAG=${1:-run}
LOG=${ENCORE_CI_LOGS:-/tmp/encore-ci}/$TAG
mkdir -p "$LOG"
# the tools it needs (pyflakes, Playwright and its Chromium...), on any PC this repo is cloned on
if ! "$ROOT/tools/setup-checks.sh" > "$LOG/setup.log" 2>&1; then
  tail -5 "$LOG/setup.log"; echo "CYCLE FAILED: the tools aren't ready (tools/setup-checks.sh)"; exit 1
fi
grep -v "^setup-checks: ready" "$LOG/setup.log" || true
[ -d "$HOME/.local/share/encore-venv/bin" ] && export PATH=$HOME/.local/share/encore-venv/bin:$PATH
[ -d "$HOME/.local/share/encore-node/node_modules" ] && export NODE_PATH=${NODE_PATH:-$HOME/.local/share/encore-node/node_modules}
export FONTCONFIG_FILE=${FONTCONFIG_FILE:-$ROOT/tools/ci-fonts.conf}   # CI's look: DejaVu first (focus-ring checks)
# on GitHub, side-by-side pictures of today's page and the new look (the owner's i1): tv_web_test saves them there at its end
[ "$TAG" = gh ] && export SIDE_BY_SIDE=${SIDE_BY_SIDE:-$LOG/side-by-side}
NEED=${ENCORE_CI_NEED_GB:-6}
LOW=${ENCORE_CI_LOW_GB:-5}
# every check's temporary folders (servers' data, clips, browsers' profiles) in one folder for this run (the owner's
# t1, 2026-12-15): taken away when the run is green, kept to look at when it isn't (said on stderr, so the last line
# stays the verdict)
RUNTMP=$(mktemp -d "${TMPDIR:-/tmp}/encore-ci-run-XXXXXX") || exit 1
export TMPDIR=$RUNTMP
GREEN=0
trap 'if [ "$GREEN" = 1 ]; then rm -rf "$RUNTMP"; else echo "(its temporary folders are kept in $RUNTMP)" >&2; fi' EXIT
cd "$ROOT" || exit 1

free_gb() { awk '/^MemAvailable/ { printf "%d", $2 / 1048576 }' /proc/meminfo; }

# room <GB>: waits, saying so, until that much memory is free (gives up after an hour)
room() {
  local need=$1 waited=0
  while [ "$(free_gb)" -lt "$need" ]; do
    [ $waited = 0 ] && echo "  waiting for memory: $(free_gb) GB free, $need GB wanted"
    sleep 20; waited=$((waited + 20))
    [ $waited -ge 3600 ] && { echo "  gave up: no room for an hour"; return 1; }
  done
  [ $waited -gt 0 ] && echo "  room again ($(free_gb) GB free): going on"
  return 0
}

# suite <name> <need GB> <timeout s> <cmd...>: one suite with the memory watch; 0 passed, 1 failed, 2 no room
suite() {
  local name=$1 need=$2 secs=$3 try rc pid short
  shift 3
  for try in 1 2 3; do
    room "$need" || return 2
    rm -f "$LOG/$name.short"
    setsid timeout "$secs" "$@" > "$LOG/$name.log" 2>&1 &   # (its own process group: stopped as one)
    pid=$!
    short=0
    while kill -0 "$pid" 2>/dev/null; do
      if [ "$(free_gb)" -lt "$LOW" ]; then
        short=1; echo "  $name: stopped, the PC is short of memory ($(free_gb) GB free); again when there's room"
        kill -TERM -- -"$pid" 2>/dev/null; sleep 3; kill -KILL -- -"$pid" 2>/dev/null
        break
      fi
      sleep 2
    done
    wait "$pid"; rc=$?
    kill -TERM -- -"$pid" 2>/dev/null   # (what it left running: a suite that crashed doesn't stop its servers)
    [ $short = 0 ] && return $(( rc == 0 ? 0 : 1 ))
    sleep 5   # (its ports let go)
  done
  echo "  $name: stopped for memory three times"
  return 2
}

fail=0
# check <name> <need> <timeout> <cmd...>: a suite, run once more alone if it fails for itself
check() {
  local name=$1
  suite "$@"; local rc=$?
  if [ $rc = 0 ]; then echo "$name ok"; return 0; fi
  if [ $rc = 2 ]; then echo "$name NOT RUN (memory)"; fail=1; return 1; fi
  cp "$LOG/$name.log" "$LOG/$name-1.log"
  echo "$name FAILED once; again alone"
  suite "$@"; rc=$?
  if [ $rc = 0 ]; then echo "$name ok the second time (flaky): $(grep -m1 -E 'Error|assert|FAILED' "$LOG/$name-1.log")"; return 0; fi
  echo "$name FAILED: $(tail -4 "$LOG/$name.log")"; fail=1; return 1
}

echo "checking $(git rev-parse --short HEAD) in $ROOT (logs: $LOG)"
rm -f "$LOG/green"
python -m pyflakes server tests tools > "$LOG/pyflakes.log" 2>&1 && echo "pyflakes ok" || { echo "pyflakes FAILED: $(head -3 "$LOG/pyflakes.log")"; fail=1; }
cd tests || exit 1
python -m pytest -q -p no:cacheprovider > "$LOG/pytest.log" 2>&1 && echo "pytest ok: $(tail -1 "$LOG/pytest.log")" || { echo "pytest FAILED: $(tail -3 "$LOG/pytest.log")"; fail=1; }
for t in smoke_test tv_smoke_test tv_addons_test livetv_test tv_anime_test security_test audit_test audit_extra_test; do
  check "$t" 2 1500 python "$t.py"
done
for t in native_bridge_test links_test passkey_test music_cast_test; do
  check "$t" "$NEED" 900 "$ROOT/tools/own-net.sh" node "$t.mjs"   # (a browser that never sees the PC network change)
done
[ $fail = 0 ] || { echo "CYCLE FAILED before the page test"; exit 1; }
suite tv_web_test "$NEED" 3000 "$ROOT/tools/own-net.sh" node tv_web_test.mjs; rc=$?
FIRST=""
if [ $rc = 1 ] || { [ $rc = 0 ] && ! grep -q "ALL TV WEB TESTS PASSED" "$LOG/tv_web_test.log"; }; then
  # (once more alone, as the other suites: a check that times out now and then shouldn't cost a whole run)
  cp "$LOG/tv_web_test.log" "$LOG/tv_web_test-1.log"
  FIRST=$(grep -E -m1 'FAILED|Error' "$LOG/tv_web_test-1.log")
  echo "tv_web_test FAILED once after $(grep -c '✓' "$LOG/tv_web_test-1.log") checks ($FIRST); again alone"
  suite tv_web_test "$NEED" 3000 "$ROOT/tools/own-net.sh" node tv_web_test.mjs; rc=$?
fi
if [ $rc = 0 ] && grep -q "ALL TV WEB TESTS PASSED" "$LOG/tv_web_test.log"; then
  echo "tv_web_test ok: $(grep -c '✓' "$LOG/tv_web_test.log") checks${FIRST:+ (the second time: flaky the first, $FIRST)}"
  git -C "$ROOT" rev-parse "HEAD^{tree}" > "$LOG/green"   # (what tools/release.sh asks for: this tree passed)
  [ -z "$(git -C "$ROOT" status --short)" ] || { echo "(the tree had changes not committed: not marked green)"; rm -f "$LOG/green"; }
  GREEN=1
  echo "CYCLE GREEN"
elif [ $rc = 2 ]; then echo "tv_web_test NOT RUN (memory)"; echo "CYCLE FAILED"; exit 1
else
  echo "tv_web_test FAILED after $(grep -c '✓' "$LOG/tv_web_test.log") checks: $(grep -E -A3 'FAILED|Error' "$LOG/tv_web_test.log" | head -6)"
  echo "CYCLE FAILED"; exit 1
fi
