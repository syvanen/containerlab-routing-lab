#!/usr/bin/env bash
# Company routers only (the ISPs belong to the instructor).
# Usage: scripts/apply-config.sh start          reset hq, factory, warehouse to the
#                                         static start state (IPv4 only) and
#                                         switch IPv6 off for the apps (ipv6-live.sh off)
#        scripts/apply-config.sh load <node>    replace one router's config with stdin
# Router config only: NAT/firewall on hq (nftables) is not touched.
set -euo pipefail
MODE="${1:-start}"
LAB=routing-lab
cd "$(dirname "$0")/.."   # the lab directory

push_frr() {  # node file   (full config, replaces running config)
  local c="clab-$LAB-$1" file="$2"
  sudo docker exec -i "$c" sh -c 'cat > /etc/frr/frr.conf' < "$file"
  if sudo docker exec "$c" test -x /usr/lib/frr/frr-reload.py; then
    sudo docker exec "$c" /usr/lib/frr/frr-reload.py --reload /etc/frr/frr.conf >/dev/null 2>&1
  else
    # fallback: wipe routing protocols + statics, then load file
    sudo docker exec "$c" sh -c '
      vtysh -c "show running-config" | grep -E "^(ip|ipv6) route " | sed "s/^/no /" > /tmp/nostatic
      vtysh -c "configure terminal" -c "no router ospf" -c "no router ospf6" \
            -c "no router bgp" >/dev/null 2>&1 || true
      [ -s /tmp/nostatic ] && vtysh -f /tmp/nostatic >/dev/null 2>&1 || true
      vtysh -f /etc/frr/frr.conf'
  fi
}

case "$MODE" in
  start)
    for node in hq factory warehouse; do
      push_frr "$node" "configs/start/$node.conf"
      echo "[start] configured $node"
    done
    scripts/ipv6-live.sh off ;;
  load)
    case "${2:-}" in hq|factory|warehouse) ;; *) echo "usage: $0 load hq|factory|warehouse < file"; exit 1 ;; esac
    push_frr "$2" /dev/stdin
    echo "[load] configured $2" ;;
  *) echo "usage: $0 start | load <node> < file"; exit 1 ;;
esac
