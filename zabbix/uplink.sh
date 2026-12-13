#!/bin/sh
# Zabbix external check (item type 10): which provider does internet traffic
# from the HQ LAN use? traceroute from the NOC probe to $1 (an internet
# address) and look for the providers' link addresses in the path.
# Prints 1 = isp (via HQ), 2 = isp2 (via Factory), 0 = no path found.
# Bound into zbx-server at /usr/lib/zabbix/externalscripts/uplink.sh.
path=$(timeout 4 traceroute -n -w 1 -q 1 -m 5 "$1" 2>/dev/null)
case "$path" in
  *" 100.64.0.1 "*) echo 1 ;;
  *" 100.64.0.5 "*) echo 2 ;;
  *) echo 0 ;;
esac
