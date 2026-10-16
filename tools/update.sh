#!/bin/sh
# Update Encore from GitHub, into the folder Docker actually runs it from.
#
#   sh /path/to/encore-src/tools/update.sh            (finds the running Encore by itself)
#   sh /path/to/encore-src/tools/update.sh /my/encore (or say where it is)
set -e
SRC=$(cd "$(dirname "$0")/.." && pwd)

# 1. newest code
echo "== getting the newest Encore from GitHub"
git -C "$SRC" pull --ff-only

# 2. where does Docker run Encore from? (compose records it on the container)
TARGET="$1"
if [ -z "$TARGET" ]; then
  TARGET=$(docker inspect encore --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' 2>/dev/null || true)
fi
if [ -z "$TARGET" ] || [ ! -f "$TARGET/docker-compose.yml" ]; then
  echo "Couldn't find the running Encore. Run again with its folder, e.g.:"
  echo "  sh $SRC/tools/update.sh /home/you/encore"
  exit 1
fi
echo "== Encore runs from: $TARGET"

# 3. install the new files there (profiles, songs and .env are never touched)
python3 "$SRC/dist/install_encore.py" "$TARGET" --force > /dev/null
echo "== files updated"

# 4. rebuild and restart Encore (re-attached to the current Tailscale container)
cd "$TARGET"
docker compose up -d --build --force-recreate encore

# 5. check
WANT=$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$SRC/server/app.py")
sleep 3
HAVE=$(docker compose exec -T encore sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' /app/server/app.py 2>/dev/null || true)
if [ "$WANT" = "$HAVE" ]; then
  echo "== done: Encore $HAVE is running. The app on your phone updates itself."
else
  echo "!! expected Encore $WANT but the container reports '${HAVE:-nothing}'."
  echo "   Send the output of:  docker compose ps  and  docker compose logs --tail 40 encore"
  exit 1
fi
