#!/bin/sh
# tools/own-net.sh <cmd...>: runs a command that sees only its own network (a network namespace: loopback, and a
# dummy link so a browser counts itself online), where the PC allows it (unshare -rn, and ip); elsewhere it just
# runs it.
# Why: Chromium drops whatever it's loading (net::ERR_NETWORK_CHANGED) each time the PC's network changes, and a
# container that restarts adds and removes a network link every few seconds: the page test timed out at a random
# check in about half its runs (docs/handover.md, 0.2.207). The browser suites use only 127.0.0.1.
if [ -z "${ENCORE_OWN_NET:-}" ] && command -v ip > /dev/null && unshare -rn true 2> /dev/null; then
  ENCORE_OWN_NET=1 exec unshare -rn "$0" "$@"
fi
if [ -n "${ENCORE_OWN_NET:-}" ]; then
  ip link set lo up
  # (with loopback alone navigator.onLine is false, and the pages show "Can't reach your server")
  ip link add encore0 type dummy 2> /dev/null && ip link set encore0 addrgenmode none 2> /dev/null
  ip addr add 10.254.254.1/24 dev encore0 2> /dev/null && ip link set encore0 up
fi
exec "$@"
