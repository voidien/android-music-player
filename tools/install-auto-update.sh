#!/bin/sh
# Turn on automatic updates for Encore: every hour the server checks GitHub (with the access
# this copy of the code already has; the repository can stay private) and updates itself
# when there's something new and nobody is listening. Also runs right away when an admin taps
# "Update now" in Encore (Manage profiles & server).
#
#   sudo sh tools/install-auto-update.sh            turn on
#   sudo sh tools/install-auto-update.sh /my/encore (if Encore isn't running right now)
#   sudo sh tools/install-auto-update.sh --remove   turn off
#   journalctl -u encore-update                     what it did
set -e
SRC=$(cd "$(dirname "$0")/.." && pwd)
if [ "$(id -u)" != 0 ]; then echo "Run it with sudo:  sudo sh $0"; exit 1; fi
if ! command -v systemctl >/dev/null; then
  echo "This server has no systemd. Add this line with 'sudo crontab -e' instead:"
  echo "  17 * * * * HOME=/root sh $SRC/tools/auto-update.sh >> /var/log/encore-update.log 2>&1"
  exit 1
fi

if [ "$1" = "--remove" ]; then
  systemctl disable --now encore-update.timer encore-update.path 2>/dev/null || true
  rm -f /etc/systemd/system/encore-update.service /etc/systemd/system/encore-update.timer /etc/systemd/system/encore-update.path
  systemctl daemon-reload
  echo "Automatic updates are off."
  exit 0
fi

TARGET="$1"
[ -z "$TARGET" ] && TARGET=$(docker inspect encore --format '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' 2>/dev/null || true)
if [ -z "$TARGET" ] || [ ! -f "$TARGET/docker-compose.yml" ]; then
  echo "Couldn't find the running Encore. Start it, or say where it is:  sudo sh $0 /home/you/encore"
  exit 1
fi

# the update runs as root (it rebuilds Docker containers); let root's git use this copy
git config --global --get-all safe.directory | grep -qx "$SRC" || git config --global --add safe.directory "$SRC"

cat > /etc/systemd/system/encore-update.service <<UNIT
[Unit]
Description=Update Encore from GitHub when there's something new
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Environment=HOME=/root
ExecStart=/bin/sh $SRC/tools/auto-update.sh
UNIT

cat > /etc/systemd/system/encore-update.timer <<UNIT
[Unit]
Description=Check for Encore updates every hour

[Timer]
OnCalendar=hourly
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
UNIT

# "Update now" in Encore's admin page leaves this file in Encore's data folder
cat > /etc/systemd/system/encore-update.path <<UNIT
[Unit]
Description=Update Encore when an admin taps "Update now"

[Path]
PathExists=$TARGET/data/update-request
Unit=encore-update.service

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now encore-update.timer encore-update.path
echo "== checking once now (this can take a minute)…"
systemctl start encore-update.service || true
journalctl -u encore-update -n 5 --no-pager -o cat || true
echo "== automatic updates are on: every hour, and when an admin taps \"Update now\" in Encore."
echo "   See what it did:  journalctl -u encore-update"
