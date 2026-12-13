#!/bin/sh
# Company edge (hq, factory): install nftables and load PAT + zone firewall
# from /etc/edge.nft (which includes /etc/edge-common.nft). Runs once at deploy, before the Docker default route
# is removed (apk needs internet). Log: /var/log/edge-setup.log
LOG=/var/log/edge-setup.log
exec 3>&1 >"$LOG" 2>&1   # fd 3 = containerlab output, rest goes to the log
set -x

if ! command -v nft >/dev/null 2>&1; then
  ok=0
  for i in 1 2 3 4 5; do
    if apk add --no-cache nftables; then ok=1; break; fi
    echo "apk attempt $i failed, retrying"; sleep 3
  done
  if [ "$ok" != 1 ]; then
    echo "EDGE: nftables install failed - NAT/firewall missing, see $LOG" >&3; exit 0
  fi
fi

if nft -f /etc/edge.nft; then
  echo "EDGE: PAT + zone firewall (inside, DMZ, internet) loaded" >&3
else
  echo "EDGE: loading /etc/edge.nft failed - see $LOG" >&3
fi
