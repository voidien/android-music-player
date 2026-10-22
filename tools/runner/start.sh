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
exec ./run.sh
