#!/usr/bin/env python3
"""One-shot Zabbix setup, run by the zbx-setup node at every deploy.

Makes a plain deploy (containerlab web UI or CLI) a complete start position:
1. puts zbx-server on the HQ LAN (in-band NOC probe 10.1.1.50) via the Docker
   socket, as root (the Zabbix image runs as uid zabbix and cannot do it itself)
2. provisions Zabbix through its API (provision.py)
Then it idles, so the node shows as running. Idempotent: safe on redeploy.

Env: ZBX_CONTAINER (clab-routing-lab-zbx-server), ZBX_URL (http://172.20.20.102:8080)
Stdlib only. Docker client follows services/looking-glass/lg.py.
"""
import http.client
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import provision  # noqa: E402

ZBX = os.environ.get("ZBX_CONTAINER", "clab-routing-lab-zbx-server")
URL = os.environ.get("ZBX_URL", "http://172.20.20.102:8080")

# in-band addressing of the Zabbix server
# (mgmt 172.20.20.0/24 stays directly connected for the DB and SNMP to routers)
NET_CMDS = [
    "ip addr replace 10.1.1.50/24 dev eth1",
    "ip -6 addr replace 2001:db8:1:1::50/64 dev eth1",
    "ip route replace default via 10.1.1.1",
    "ip -6 route replace default via 2001:db8:1:1::1",
]


class DockerSocket(http.client.HTTPConnection):
    def __init__(self, path="/var/run/docker.sock", timeout=60):
        super().__init__("localhost", timeout=timeout)
        self.sock_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.sock_path)


def docker(method, path, body=None):
    conn = DockerSocket()
    conn.request(method, path, json.dumps(body) if body is not None else None,
                 {"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    if resp.status >= 300:
        raise RuntimeError(f"docker {path}: {resp.status} {data[:200]!r}")
    return data


def run_root(container, shell_cmd):
    """Run a shell command as root in a container; return (exit code, output)."""
    ex = json.loads(docker("POST", f"/containers/{container}/exec",
                           {"Cmd": ["sh", "-c", shell_cmd], "User": "root",
                            "AttachStdout": True, "AttachStderr": True, "Tty": True}))
    out = docker("POST", f"/exec/{ex['Id']}/start", {"Detach": False, "Tty": True})
    code = json.loads(docker("GET", f"/exec/{ex['Id']}/json"))["ExitCode"]
    return code, out.decode(errors="replace").strip()


def log(msg):
    print(f"zbx-setup: {msg}", flush=True)


def setup_network():
    # containerlab adds the data links after the containers start: wait for them
    for _ in range(120):
        try:
            if run_root(ZBX, "ip link show eth1")[0] == 0:
                break
        except Exception:  # noqa: BLE001  (container not there yet)
            pass
        time.sleep(2)
    else:
        sys.exit("zbx-setup: zbx-server eth1 never appeared")
    for cmd in NET_CMDS:
        code, out = run_root(ZBX, cmd)
        if code != 0:
            sys.exit(f"zbx-setup: '{cmd}' failed ({code}): {out}")
    log("zbx-server in-band address set")


def main():
    setup_network()
    provision.URL = URL.rstrip("/") + "/api_jsonrpc.php"
    for attempt in range(1, 6):
        try:
            provision.main()
            break
        except Exception as e:  # noqa: BLE001  (fresh Zabbix can be slow; provision is idempotent)
            log(f"provisioning attempt {attempt} failed: {e}")
            time.sleep(30)
    else:
        sys.exit("zbx-setup: provisioning failed")
    log("done")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
