#!/bin/bash
# First start: register with GitHub (a one-time code from the repository's "New self-hosted
# runner" page). Later starts: just run. Its settings live in the "state" volume.
set -e
cd /opt/runner
for f in .runner .credentials .credentials_rsaparams; do
  [ -f "/opt/state/$f" ] && cp "/opt/state/$f" .
done
if [ ! -f .runner ]; then
  if [ -z "$RUNNER_TOKEN" ]; then echo "No RUNNER_TOKEN: run tools/install-runner.sh again with a fresh code from GitHub"; exit 1; fi
  ./config.sh --unattended --replace --url "$REPO_URL" --token "$RUNNER_TOKEN" \
    --name "${RUNNER_NAME:-encore-server}" --labels "self-hosted,encore" --work /opt/runner/_work
  for f in .runner .credentials .credentials_rsaparams; do cp "$f" /opt/state/; done
fi
# Gradle (the Android builds) takes every core and gigabytes by default: keep it modest, so builds
# on a machine that also runs Encore don't make its videos stall
mkdir -p /home/runner/.gradle
cat > /home/runner/.gradle/gradle.properties <<PROPS
org.gradle.jvmargs=-Xmx2g -XX:MaxMetaspaceSize=512m
org.gradle.workers.max=${RUNNER_WORKERS:-2}
kotlin.daemon.jvmargs=-Xmx1g
org.gradle.daemon=false
PROPS
# lowest CPU and disk priority for everything it starts
if command -v ionice >/dev/null; then exec ionice -c3 nice -n 19 ./run.sh; fi
exec nice -n 19 ./run.sh
