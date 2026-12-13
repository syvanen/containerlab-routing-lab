#!/bin/sh
# Install and start an SNMP agent in an FRR router container, so Zabbix can
# poll interfaces over the management network. Runs once at deploy, before
# the Docker default route is removed (it needs internet for apk).
# Log: /var/log/snmp-setup.log inside the router.
LOG=/var/log/snmp-setup.log
exec 3>&1 >"$LOG" 2>&1   # fd 3 = containerlab output, rest goes to the log
set -x

if ! command -v snmpd >/dev/null 2>&1; then
  ok=0
  for i in 1 2 3 4 5; do
    if apk add --no-cache net-snmp; then ok=1; break; fi
    echo "apk attempt $i failed, retrying"; sleep 3
  done
  if [ "$ok" != 1 ]; then
    echo "SNMP: install failed - see $LOG" >&3; exit 0
  fi
fi

mkdir -p /etc/snmp
cat > /etc/snmp/snmpd.conf <<'EOF'
rocommunity public
agentAddress udp:161
sysLocation course-lab
EOF

SNMPD=$(command -v snmpd || echo /usr/sbin/snmpd)
# -C: read only this file. Without it snmpd reads /etc/snmp/snmpd.conf twice
# (default path + -c), binds udp:161 twice and exits: "Error opening specified
# endpoint". The "systemstats_linux: unexpected header length" warnings are harmless.
"$SNMPD" -C -c /etc/snmp/snmpd.conf -Lf /var/log/snmpd.log
sleep 1
if pgrep snmpd >/dev/null 2>&1; then echo "SNMP: running" >&3; else echo "SNMP: snmpd did not start - see $LOG" >&3; fi
