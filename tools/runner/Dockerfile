# Encore's GitHub Actions runner, on your own server: the checks and the Android builds run here
# instead of on GitHub's machines (whose minutes are limited). See tools/install-runner.sh.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive \
    ANDROID_HOME=/opt/android-sdk ANDROID_SDK_ROOT=/opt/android-sdk \
    AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache RUNNER_TOOL_CACHE=/opt/hostedtoolcache

# what GitHub's own ubuntu-latest has that the workflows use
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git jq sudo unzip zip xz-utils tar gnupg lsb-release \
      python3 python3-pip python3-venv ffmpeg openjdk-17-jdk-headless \
      libicu74 libkrb5-3 zlib1g liblttng-ust1t64 \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/githubcli.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
 && apt-get install -y --no-install-recommends gh nodejs \
 && rm -rf /var/lib/apt/lists/*

# Chromium's system libraries for the page tests (the browser itself comes with each run)
RUN npx -y playwright@1.56.1 install-deps chromium && rm -rf /var/lib/apt/lists/* /root/.npm

# the Android SDK the two apps build against (compileSdk 35, AGP 8.7)
RUN mkdir -p "$ANDROID_HOME/cmdline-tools" \
 && curl -fsSL -o /tmp/tools.zip https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip \
 && unzip -q /tmp/tools.zip -d "$ANDROID_HOME/cmdline-tools" && mv "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest" && rm /tmp/tools.zip \
 && yes | "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --licenses >/dev/null \
 && "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" "platforms;android-35" "build-tools;34.0.0" "build-tools;35.0.0" "platform-tools" >/dev/null

# the runner itself (it keeps itself up to date), as a user that may sudo (some steps apt-get)
RUN useradd -m -s /bin/bash runner && echo "runner ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/runner \
 && mkdir -p /opt/runner/_work /opt/state /home/runner/.gradle /home/runner/.cache "$AGENT_TOOLSDIRECTORY" \
 && chown -R runner:runner /opt/runner /opt/state /home/runner "$AGENT_TOOLSDIRECTORY" "$ANDROID_HOME" \
 && v=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | tr -d v) \
 && curl -fsSL "https://github.com/actions/runner/releases/download/v$v/actions-runner-linux-x64-$v.tar.gz" | tar -xz -C /opt/runner \
 && chown -R runner:runner /opt/runner
COPY --chown=runner:runner start.sh /opt/start.sh
USER runner
WORKDIR /opt/runner
ENTRYPOINT ["/bin/bash", "/opt/start.sh"]
