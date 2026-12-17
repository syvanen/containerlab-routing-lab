#!/usr/bin/env bash
# CLI alternative to deploying from the web UI: deploy, then wait until the
# zbx-setup node has configured Zabbix.
# Usage: scripts/start-lab.sh [topology file]   (default routing-lab.clab.yml)
set -euo pipefail
cd "$(dirname "$0")/.."   # the lab directory
LAB=routing-lab
TOPO="${1:-routing-lab.clab.yml}"

sudo containerlab deploy -t "$TOPO" --reconfigure

echo "== waiting for zbx-setup (zbx-server in-band address + Zabbix provisioning)"
for _ in $(seq 1 120); do
  if sudo docker logs "clab-$LAB-zbx-setup" 2>&1 | grep -q '^zbx-setup: done'; then break; fi
  sleep 5
done
sudo docker logs "clab-$LAB-zbx-setup" 2>&1 | tail -5

echo
echo "Lab ready."
echo "  Zabbix:        http://localhost:8080  (Admin / zabbix)"
echo "  Looking glass: http://localhost:8081  (ISP, read-only)"
