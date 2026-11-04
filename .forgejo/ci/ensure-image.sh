#!/bin/sh
# Makes sure the runner's own Docker (Docker-in-Docker, from ~/Projects/forgejo/runner-kit) has Encore's CI image,
# encore-ci:1, built from .forgejo/ci/Dockerfile as it is now. Built once, and again whenever the Dockerfile changes
# (the image carries the Dockerfile's hash as a label). Runs in the plan job of .forgejo/workflows/checks.yml.
set -eu
cd "$(dirname "$0")"
TAG=encore-ci:1
HASH=$(sha256sum Dockerfile | cut -c1-16)

# the Docker command line, if the job image has none (the runner sets DOCKER_HOST and its certificates)
if ! command -v docker >/dev/null 2>&1; then
  curl -fsSL -o /tmp/docker.tgz https://download.docker.com/linux/static/stable/x86_64/docker-29.9.2.tgz
  echo "9ac225999fd5e863f7694c728ef23d480616b1e5639328fa309befd4243d69eb  /tmp/docker.tgz" | sha256sum -c - >/dev/null
  tar -xzf /tmp/docker.tgz -C /tmp docker/docker
  rm /tmp/docker.tgz
  PATH=/tmp/docker:$PATH
fi

HAVE=$(docker image inspect -f '{{ index .Config.Labels "encore.ci.dockerfile" }}' "$TAG" 2>/dev/null || true)
if [ "$HAVE" = "$HASH" ]; then
  echo "$TAG is up to date (Dockerfile $HASH)."
  exit 0
fi
echo "Building $TAG (Dockerfile $HASH, had ${HAVE:-none}). The first time takes about 10 minutes."
docker build --label "encore.ci.dockerfile=$HASH" -t "$TAG" .
docker image prune -f >/dev/null   # (the image it replaced)
