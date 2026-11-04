# Encore's CI image for Forgejo Actions: everything the checks and the app builds need, built once on each runner
# (by .forgejo/ci/ensure-image.sh, in the runner's own Docker) instead of downloaded on every run.
#
# Ubuntu 24.04 like GitHub's runners the tests were written on: Python 3.12 (the server's Dockerfile uses 3.12),
# DejaVu Sans as the default font (tv_web_test's "no focus ring is cut off" measures text), JDK 17 for Gradle.
# Every version is pinned; change one here and the next run rebuilds the image by itself.
FROM docker.io/library/eclipse-temurin:17.0.21_9-jdk-noble

ENV DEBIAN_FRONTEND=noninteractive \
    ANDROID_HOME=/opt/android-sdk \
    NODE_PATH=/opt/encore-node/node_modules \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    PATH=/opt/venv/bin:/opt/node/bin:/opt/android-sdk/cmdline-tools/latest/bin:/opt/android-sdk/platform-tools:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git unzip xz-utils python3 python3-venv ffmpeg fonts-dejavu-core shellcheck \
    && rm -rf /var/lib/apt/lists/*

# Node (actions/checkout runs on it too), with Playwright and its Chromium
RUN curl -fsSL -o /tmp/node.tar.xz https://nodejs.org/dist/v22.23.4/node-v22.23.4-linux-x64.tar.xz \
    && echo "1805bcd35e6815559bd2eb97db438d3fdb0eb3a5e6a977b7c1badca76337e9ce  /tmp/node.tar.xz" | sha256sum -c - \
    && mkdir -p /opt/node && tar -xJf /tmp/node.tar.xz -C /opt/node --strip-components=1 && rm /tmp/node.tar.xz \
    && mkdir -p /opt/encore-node && cd /opt/encore-node && npm init -y >/dev/null && npm i --no-fund --no-audit playwright@1.56.1 \
    && npx playwright install --with-deps chromium && rm -rf /var/lib/apt/lists/*

# Python: what the server and its tests use (the same pins as checks.yml)
RUN python3 -m venv /opt/venv \
    && pip install --no-cache-dir "ytmusicapi==1.12.3" "yt-dlp==2026.8.19" "pytest==9.2.0" "pyflakes==4.1.0" "cryptography==50.0.2"

# The Android SDK: command-line tools 23.0, the platform both apps compile against, AGP 8.7's build tools
RUN curl -fsSL -o /tmp/clt.zip https://dl.google.com/android/repository/commandlinetools-linux-16111833_latest.zip \
    && echo "e025545c62a8e64c7559119566a569fb1dec5f60  /tmp/clt.zip" | sha1sum -c - \
    && mkdir -p /opt/android-sdk/cmdline-tools && unzip -q /tmp/clt.zip -d /tmp/clt && mv /tmp/clt/cmdline-tools /opt/android-sdk/cmdline-tools/latest \
    && rm -rf /tmp/clt /tmp/clt.zip \
    && yes | sdkmanager --licenses >/dev/null \
    && sdkmanager --install "platform-tools" "platforms;android-35" "build-tools;34.0.0" "build-tools;35.0.0" >/dev/null
