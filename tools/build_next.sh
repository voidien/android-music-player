#!/bin/sh
# Builds Encore TV's new look (docs/ui-overhaul-research.md section 8) and puts it in web-tv/next/, which the server
# serves at /next/. It's AIOStreams' web app (AGPL-3.0, github.com/Viren070/AIOStreams) with Encore's changes, kept in
# its own repo with their history: ENCORE_WEB (default: ../encore-web beside this checkout), branch `encore`.
#
#   sh tools/build_next.sh            build from the fork's checked-out commit
#   sh tools/build_next.sh --check    only say whether web-tv/next matches the fork's commit
#
# Needs Node 24 and pnpm 11 (corepack): NODE24 (default ~/.local/share/encore-node24). The built files are kept in git
# (each unchanged file once), and the installer copies web-tv/next from this checkout (tools/build_installer.py).
set -eu
SRC=$(cd "$(dirname "$0")/.." && pwd)
WEB=${ENCORE_WEB:-$(cd "$SRC/.." && pwd)/encore-web}
NODE24=${NODE24:-$HOME/.local/share/encore-node24}
OUT="$SRC/web-tv/next"

[ -d "$WEB/packages/web" ] || { echo "No fork at $WEB (set ENCORE_WEB)" >&2; exit 1; }
COMMIT=$(git -C "$WEB" rev-parse --short=10 HEAD)
if [ "${1:-}" = "--check" ]; then
  have=$(sed -n 's/^commit //p' "$OUT/BUILD" 2>/dev/null || true)
  [ "$have" = "$COMMIT" ] && { echo "web-tv/next is the fork's $COMMIT"; exit 0; }
  echo "web-tv/next is ${have:-not built}, the fork is at $COMMIT: run sh tools/build_next.sh" >&2; exit 1
fi
[ -z "$(git -C "$WEB" status --porcelain --untracked-files=no)" ] || { echo "The fork has uncommitted changes: commit them first (a build is a commit)" >&2; exit 1; }

export PATH="$NODE24/bin:$PATH" COREPACK_HOME="$NODE24/corepack" COREPACK_ENABLE_DOWNLOAD_PROMPT=0
cd "$WEB"
# (install scripts skipped: nothing from the dependency tree runs here)
corepack pnpm install --frozen-lockfile --ignore-scripts --filter "@aiostreams/web..." > /dev/null
cd packages/web
# every wording in the catalog, or it shows as a code like "xGqD5I" (0.2.241-0.2.242 shipped two toasts so)
corepack pnpm exec lingui extract --locale en-GB > /dev/null
if ! git diff --quiet -- src/locales/en-GB.po; then
  git checkout -q -- src/locales/en-GB.po
  echo "The fork's wording isn't all in src/locales/en-GB.po: run lingui extract --locale en-GB there and commit it" >&2; exit 1
fi
rm -rf dist-encore
corepack pnpm exec rsbuild build --env-mode encore > /dev/null

rm -rf "$OUT"
cp -r dist-encore "$OUT"
printf 'commit %s\nbranch %s\nsource %s\n' "$COMMIT" "$(git -C "$WEB" rev-parse --abbrev-ref HEAD)" \
  "AIOStreams' web app (AGPL-3.0) with Encore's changes; the source: Account → Source code" > "$OUT/BUILD"

# its source (Account → Source code, server/app.py source_archive): Encore's changes to the AIOStreams release it
# starts from, as a plain diff (no names or addresses: `git diff`, not format-patch)
BASE=$(git -C "$WEB" describe --tags --abbrev=0 --match 'v*')
SRCDIR="$SRC/web-tv/next-source"
rm -rf "$SRCDIR"
mkdir -p "$SRCDIR"
git -C "$WEB" diff --no-color "$BASE..HEAD" > "$SRCDIR/encore-web.diff"
cat > "$SRCDIR/README.txt" <<TXT
Encore TV's new look (web-tv/next) is AIOStreams' web app with Encore's changes.

  AIOStreams: https://github.com/Viren070/AIOStreams (GNU AGPL-3.0), release $BASE
  Encore's changes: encore-web.diff here (fork commit $COMMIT)

To build it: clone AIOStreams, check out $BASE, apply the changes (git apply encore-web.diff), then with Node 24 and
pnpm 11: pnpm install --filter "@aiostreams/web..." and in packages/web: pnpm exec rsbuild build --env-mode encore
The files land in packages/web/dist-encore, which Encore serves at /next/ from web-tv/next.
TXT
echo "web-tv/next: the fork's $COMMIT, $(find "$OUT" -type f | wc -l) files, $(du -sh "$OUT" | cut -f1)"
