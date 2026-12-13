#!/bin/sh
# tools/gh-ci.sh: the release gate since 2026-12-12 (the owner: "allow GitHub to gate releases. Use minimal local
# resources"). It pushes this worktree's commit (committed, clean) to origin as roadie/ci-<commit>; Forgejo mirrors
# every branch to GitHub, where .github/workflows/checks.yml runs all of tools/ci-full.sh on it (about 15 minutes,
# free: the repo is public). It waits for that run on exactly this commit, asking GitHub once a minute (nothing heavy
# runs here), and ends with its verdict: "CYCLE GREEN" as its last line when it passed (then
# tools/release.sh gh <old> <new> <message file> [<handover line file>]), else the failing part of its log.
set -eu
REPO=voidien/android-music-player
WF=checks.yml
cd "$(dirname "$0")/.."
[ -z "$(git status --short)" ] || { echo "not checked: the worktree has changes"; git status --short | head; exit 1; }
SHA=$(git rev-parse HEAD)
BR=roadie/ci-$(git rev-parse --short=10 HEAD)
git push -q origin "HEAD:refs/heads/$BR"
echo "pushed $BR; waiting for GitHub's Checks on it"
id=""
for i in $(seq 1 30); do
  id=$(gh run list -R "$REPO" --workflow "$WF" --commit "$SHA" --json databaseId -q '.[0].databaseId' 2> /dev/null || true)
  [ -n "$id" ] && break
  sleep 20
done
[ -n "$id" ] || { echo "CYCLE FAILED: no Checks run for $SHA on GitHub after 10 minutes (is Forgejo's mirror pushing?)"; exit 1; }
echo "run $id: https://github.com/$REPO/actions/runs/$id"
# gh run watch can return early (a dropped connection, 2026-12-13 on 0.2.295), so keep at it until GitHub says the
# run is completed; 90 minutes at most.
end=$(( $(date +%s) + 5400 ))
until [ "$(gh run view "$id" -R "$REPO" --json status -q .status 2> /dev/null || true)" = completed ]; do
  [ "$(date +%s)" -lt "$end" ] || { echo "CYCLE FAILED: run $id still not completed after 90 minutes"; exit 1; }
  gh run watch "$id" -R "$REPO" --interval 60 > /dev/null 2>&1 || sleep 30
done
c=$(gh run view "$id" -R "$REPO" --json conclusion -q .conclusion)
if [ "$c" = success ]; then
  echo "CYCLE GREEN"
else
  gh run view "$id" -R "$REPO" --log-failed 2> /dev/null | grep -E "FAILED|Error|CYCLE" | cut -c1-400 | tail -15 || true
  echo "CYCLE FAILED on GitHub ($c): its logs with gh run download $id -R $REPO -n ci-logs"
  exit 1
fi
