#!/bin/sh
# Builds Encore TV's new look into web-tv/next/ from what this checkout says it is: web-tv/next-source (AIOStreams'
# release `base` plus Encore's changes, encore-web.diff, made by tools/build_next.sh --source). GitHub's Checks runs it
# before the checks (the owner's n5, 2026-12-13: the new look built on GitHub, so the owner's PC runs only git), and
# tools/release.sh gh releases that same build, from the green run's web-tv-next download.
#
#   sh tools/next_from_source.sh [work folder]    (default: a new folder under $RUNNER_TEMP or /tmp)
#
# Needs git, Node 24 and pnpm 11 (corepack): NODE24 as tools/build_next.sh.
set -eu
SRC=$(cd "$(dirname "$0")/.." && pwd)
S="$SRC/web-tv/next-source"
BASE=$(sed -n 's/^base //p' "$S/BUILD")
COMMIT=$(sed -n 's/^commit //p' "$S/BUILD")
[ -n "$BASE" ] && [ -n "$COMMIT" ] || { echo "web-tv/next-source/BUILD names no base or commit: run sh tools/build_next.sh --source" >&2; exit 1; }
W=${1:-$(mktemp -d "${RUNNER_TEMP:-/tmp}/encore-web.XXXXXX")}
rm -rf "$W/aio"
git clone -q --depth 1 --branch "$BASE" https://github.com/Viren070/AIOStreams.git "$W/aio"
cd "$W/aio"
git apply --binary --whitespace=nowarn "$S/encore-web.diff"
# (a commit, so tools/build_next.sh's checks on the tree - nothing uncommitted, the wording catalog - work as on the PC)
git -c user.name=build -c user.email=build@localhost add -A
git -c user.name=build -c user.email=build@localhost commit -q -m "Encore's changes ($COMMIT)"
sh "$SRC/tools/build_next.sh" --ci "$W/aio"
