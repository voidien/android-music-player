#!/bin/bash
# tools/release.sh <tag> <old version> <new version> <message file> [<handover line file>]: releases the tree this
# worktree has, which GitHub's Checks passed (<tag> gh: tools/gh-ci.sh, the gate since 2026-12-12) or
# tools/ci-full.sh <tag> on this PC, as one commit on top of the release branches.
# - it refuses unless that run was green on exactly this tree, the worktree is clean, and the release branches are
#   where this release starts from (it builds on the newest release: the parent is read from origin);
# - it puts the handover line (if given) after the old version's in docs/handover.md, bumps the version in the five
#   places it's written, adds the server's What's new entry (tools/server_changes.py, from the message's title and
#   "- " lines), builds the installer, squashes it all onto the last release and pushes both release branches.
# Every push restarts the owner's servers (they update from the release branch): one release at a time.
set -euo pipefail
TAG=$1 OLD=$2 NEW=$3 MSG=$4 LINE=${5:-}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
[ -d "$HOME/.local/share/encore-venv/bin" ] && export PATH=$HOME/.local/share/encore-venv/bin:$PATH
GREEN=${ENCORE_CI_LOGS:-/tmp/encore-ci}/$TAG/green
[ -z "$(git status --short)" ] || { echo "not released: the worktree has changes"; git status --short | head; exit 1; }
if [ "$TAG" = gh ]; then   # (the gate since 2026-12-12: GitHub's Checks on exactly this commit, tools/gh-ci.sh)
  SHA=$(git rev-parse HEAD)
  ok=$(gh run list -R voidien/android-music-player --workflow checks.yml --commit "$SHA" --json conclusion -q '[.[] | select(.conclusion == "success")] | length')
  [ "${ok:-0}" -ge 1 ] || { echo "not released: GitHub's Checks weren't green on $SHA (tools/gh-ci.sh)"; exit 1; }
else   # (a full run on this PC, when the owner asks for one)
  [ -f "$GREEN" ] && [ "$(cat "$GREEN")" = "$(git rev-parse 'HEAD^{tree}')" ] || { echo "not released: tools/ci-full.sh $TAG wasn't green on this tree"; exit 1; }
fi
TESTED=$(git rev-parse --short=10 HEAD)
git fetch -q origin ccr-24ed2358-dv4y3a android-app
PARENT=$(git rev-parse origin/ccr-24ed2358-dv4y3a)
[ "$PARENT" = "$(git rev-parse origin/android-app)" ] || { echo "not released: the two release branches differ"; exit 1; }
git merge-base --is-ancestor "$PARENT" HEAD || { echo "not released: this isn't built on the last release ($PARENT)"; exit 1; }
grep -q "\"${OLD//./\\.}\"" server/app.py || { echo "not released: the server isn't at $OLD"; exit 1; }
# (What's new shows the "- " lines; a version without one fails tests/test_changes.py until the next release: 0.2.253 had none)
grep -qE '^- [^ ]' "$MSG" || { echo "not released: $MSG has no \"- \" line for What's new (even \"- Nothing changes for you: ...\")"; exit 1; }

# (the owner's n5, 2026-12-13) the new look as GitHub's Checks built and tested it from web-tv/next-source: that same
# build, from the green run's web-tv-next download, is what goes out (the owner's PC builds nothing)
if [ "$TAG" = gh ] && [ -f web-tv/next-source/BUILD ]; then
  RUN=$(gh run list -R voidien/android-music-player --workflow checks.yml --commit "$SHA" --json databaseId,conclusion \
        -q '[.[] | select(.conclusion == "success")][0].databaseId')
  NX=$(mktemp -d)
  gh run download "$RUN" -R voidien/android-music-player -n web-tv-next -D "$NX/next" \
    || { echo "not released: run $RUN has no web-tv-next (the new look it built)"; exit 1; }
  want=$(sed -n 's/^commit //p' web-tv/next-source/BUILD); got=$(sed -n 's/^commit //p' "$NX/next/BUILD" 2>/dev/null || true)
  [ -n "$want" ] && [ "$got" = "$want" ] || { echo "not released: run $RUN built the new look from ${got:-nothing}, web-tv/next-source is $want"; exit 1; }
  rm -rf web-tv/next && mv "$NX/next" web-tv/next && rmdir "$NX"
  echo "the new look: the fork's $want, as run $RUN built it"
fi

if [ -n "$LINE" ]; then
  python3 - "$OLD" "$LINE" <<'PY'
import sys
old, linefile = sys.argv[1], sys.argv[2]
p = "docs/handover.md"
lines = open(p).read().split("\n")
# (a batched release has several lines, one per step: after the last of them; "- **0.2.N** (built as …)" counts too)
heads = [i for i, l in enumerate(lines) if l.startswith((f"- **{old}:**", f"- **{old}** "))]
if not heads:
    sys.exit(f"not released: docs/handover.md has no \"- **{old}:**\" line to put this release's after")
end = heads[-1] + 1
while end < len(lines) and lines[end].startswith("  "):
    end += 1
lines[end:end] = open(linefile).read().rstrip("\n").split("\n")
open(p, "w").write("\n".join(lines))
PY
fi
o=${OLD//./\\.}
FILES="server/app.py web/sw.js web-tv/sw.js web-tv/app.js web/app.js"
sed -i "s/\"$o\"/\"$NEW\"/" $FILES
for f in $FILES; do
  n=$(grep -c "\"${NEW//./\\.}\"" "$f" || true); m=$(grep -c "\"$o\"" "$f" || true)
  [ "$n" = 1 ] && [ "$m" = 0 ] || { echo "version bump wrong in $f: new $n old $m (nothing pushed; git checkout . to undo)"; exit 1; }
done
python3 tools/server_changes.py --next "$MSG"
python tools/build_installer.py | tail -1
git add -A
git reset -q --soft "$PARENT"
git commit -q -F "$MSG"
sha=$(git rev-parse HEAD)
echo "release $NEW = $sha"
git push -q origin "$sha:ccr-24ed2358-dv4y3a" "$sha:android-app"
git ls-remote origin ccr-24ed2358-dv4y3a android-app
# (the branch tools/gh-ci.sh pushed for GitHub's Checks has done its job: gone, here and, through the mirror, there)
git push -q origin --delete "roadie/ci-$TESTED" 2> /dev/null || true
