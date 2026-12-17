#!/usr/bin/env bash
# Switch IPv6 on/off for the applications (course Lab 5, last step).
# The routers are the students' job; this is the "app team" part:
#   on  -> dns.corp starts answering AAAA records, Zabbix IPv6 checks enabled
#   off -> no AAAA (clients use IPv4 only), Zabbix IPv6 checks disabled
# Run in Lab 5 when the lab text tells you to.
set -euo pipefail
case "${1:-}" in on|off) ;; *) echo "usage: $0 on|off"; exit 1 ;; esac
LAB=routing-lab
if [ "$1" = on ]; then
  sudo docker exec "clab-$LAB-dns" touch /run/ipv6-live
else
  sudo docker exec "clab-$LAB-dns" rm -f /run/ipv6-live
fi
echo "dns: AAAA records $([ "$1" = on ] && echo served || echo hidden)"
sudo docker exec "clab-$LAB-zbx-setup" python3 /z/ipv6_live.py "$1"
