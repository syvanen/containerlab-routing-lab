#!/usr/bin/env python3
"""Enable or disable the Zabbix IPv6 checks (hosts named *-v6).

Run inside the zbx-setup node by scripts/ipv6-live.sh on|off.
Usage: ipv6_live.py on|off [http://172.20.20.102:8080]
"""
import os
import sys

import provision

if len(sys.argv) < 2 or sys.argv[1] not in ("on", "off"):
    sys.exit(__doc__)
# provision reads sys.argv[1] as its URL at import: always set it here
url = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("ZBX_URL", "http://172.20.20.102:8080")
provision.URL = url.rstrip("/") + "/api_jsonrpc.php"
status = 0 if sys.argv[1] == "on" else 1
provision.TOKEN = provision.call("user.login", {"username": provision.USER, "password": provision.PASSWORD})
hosts = provision.call("host.get", {"filter": {"host": provision.V6_HOSTS}, "output": ["hostid", "host"]})
if hosts:
    provision.call("host.massupdate", {"hosts": [{"hostid": h["hostid"]} for h in hosts], "status": status})
print(f"zabbix: {len(hosts)} IPv6 hosts {'enabled' if status == 0 else 'disabled'}:",
      ", ".join(sorted(h["host"] for h in hosts)))
