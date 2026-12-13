#!/bin/sh
# Zabbix external check (item type 10): does DNS server $1 resolve name $2?
# Prints 1 (answer) or 0 (no answer / NXDOMAIN). net.dns is agent-only in
# Zabbix 7.0, and this lab has no agents. Bound into zbx-server at
# /usr/lib/zabbix/externalscripts/dnscheck.sh. The timeout keeps us under
# Zabbix's item timeout, so a dead server gives 0 instead of "not supported".
timeout 2 nslookup "$2" "$1" >/dev/null 2>&1 && echo 1 || echo 0
