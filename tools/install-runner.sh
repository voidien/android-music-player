#!/bin/sh
# Run Encore's GitHub Actions jobs (the checks and the Android app builds) on this server
# instead of GitHub's machines, whose free minutes are limited. Minutes on your own machine
# are free. It runs in its own Docker container, with a low CPU share (Encore comes first).
#
#   sudo sh tools/install-runner.sh <code>   start it (the code: see below; once)
#   sudo sh tools/install-runner.sh --remove stop it and remove it
#   docker logs -f encore-runner             what it's doing
#
# The code: on GitHub, open the repository → Settings → Actions → Runners → "New self-hosted
# runner", and copy the token from the "./config.sh --url ... --token XXXX" line (it lasts an
# hour, and is only needed the first time). Then, so the jobs go to this server: Settings →
# Secrets and variables → Actions → Variables → New repository variable: ENCORE_RUNNER, value
# self-hosted. (Delete that variable to go back to GitHub's machines, e.g. while this server's off.)
set -e
DIR=$(cd "$(dirname "$0")/runner" && pwd)
if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo sh $0 $*"; exit 1; fi
command -v docker >/dev/null || { echo "Docker isn't installed here."; exit 1; }
cd "$DIR"
if [ "$1" = "--remove" ]; then
  docker compose down -v
  echo "The runner is gone. Remove it on GitHub too (Settings → Actions → Runners), and delete the ENCORE_RUNNER variable."
  exit 0
fi
case "$(uname -m)" in
  x86_64|amd64) ;;
  *) echo "This server is $(uname -m): the Android build tools only run on x86_64 Linux. Keep using GitHub's machines."; exit 1 ;;
esac
free_gb=$(df -Pk /var/lib/docker 2>/dev/null | awk 'NR==2 {print int($4/1048576)}')
[ -n "$free_gb" ] && [ "$free_gb" -lt 12 ] && { echo "Only ${free_gb} GB free for Docker: the runner needs about 10 GB (Android SDK, tools, caches)."; exit 1; }
url=$(git -C "$DIR/../.." remote get-url origin 2>/dev/null | sed -e 's#git@github.com:#https://github.com/#' -e 's#\.git$##' -e 's#https://[^@]*@#https://#')
case "$url" in https://github.com/*/*) ;; *) url=https://github.com/voidien/android-music-player ;; esac
if docker volume inspect runner_state >/dev/null 2>&1 && [ -z "$1" ]; then
  echo "Already registered: starting it again."
else
  [ -n "$1" ] || { sed -n '9,14p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
fi
printf 'REPO_URL=%s\nRUNNER_TOKEN=%s\nRUNNER_NAME=%s\n' "$url" "$1" "encore-$(hostname | tr -cd 'A-Za-z0-9-' | cut -c1-30)" > .env
chmod 600 .env
echo "Building the runner (the first time takes 10-15 minutes: the Android SDK and Chromium's libraries)..."
docker compose up -d --build
sleep 20
docker logs --tail 20 encore-runner
# the code is only needed once: don't keep it around
sed -i 's/^RUNNER_TOKEN=.*/RUNNER_TOKEN=/' .env
echo
echo "Done. It shows on GitHub under Settings → Actions → Runners (\"Idle\" when ready)."
echo "Last step, if you haven't: the repository variable ENCORE_RUNNER = self-hosted (see the top of this script)."
