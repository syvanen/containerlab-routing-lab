#!/usr/bin/env python3
"""ISP looking glass for the course lab.

Read-only web view into the ISP routers, like a real carrier looking glass.
Runs a fixed allow-list of commands on the ISP containers through the Docker
socket. No free-form commands; arguments must be valid IPv4/IPv6 addresses or
prefixes (the address family of the argument picks the BGP/RIB table).

Env:
  LG_ROUTERS  "isp=clab-routing-lab-isp,isp2=clab-routing-lab-isp2,transit=clab-routing-lab-transit"
  LG_PORT     8000
Stdlib only.
"""
import html
import http.client
import ipaddress
import json
import os
import re
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROUTERS = dict(
    item.split("=", 1)
    for item in os.environ.get("LG_ROUTERS", "isp=clab-routing-lab-isp").split(",")
    if "=" in item
)
PORT = int(os.environ.get("LG_PORT", "8000"))

def af(a):
    """BGP address family for an (already validated) argument."""
    return "ipv6" if ":" in a else "ipv4"


# query id: (label, argument kind, command builder)
QUERIES = {
    "summary": ("BGP summary (IPv4 + IPv6)", None,
                lambda a: ["vtysh", "-c", "show bgp summary"]),
    "table": ("BGP table IPv4", None,
              lambda a: ["vtysh", "-c", "show bgp ipv4 unicast"]),
    "table6": ("BGP table IPv6", None,
               lambda a: ["vtysh", "-c", "show bgp ipv6 unicast"]),
    "route": ("BGP route lookup", "prefix",
              lambda a: ["vtysh", "-c", f"show bgp {af(a)} unicast {a}"]),
    "received": ("Routes received from neighbor", "address",
                 lambda a: ["vtysh", "-c", f"show bgp {af(a)} unicast neighbors {a} received-routes"]),
    "accepted": ("Routes accepted from neighbor", "address",
                 lambda a: ["vtysh", "-c", f"show bgp {af(a)} unicast neighbors {a} routes"]),
    "advertised": ("Routes advertised to neighbor", "address",
                   lambda a: ["vtysh", "-c", f"show bgp {af(a)} unicast neighbors {a} advertised-routes"]),
    "rib": ("Routing table (RIB), optional address/prefix", "optional-prefix",
            lambda a: ["vtysh", "-c", (f"show {'ipv6' if ':' in a else 'ip'} route {a}").strip()]),
    "rib6": ("Routing table IPv6 (RIB)", None,
             lambda a: ["vtysh", "-c", "show ipv6 route"]),
    "ping": ("Ping", "address",
             lambda a: ["ping", "-c", "3", "-W", "1", a]),
    "traceroute": ("Traceroute", "address",
                   lambda a: ["traceroute", "-n", "-w", "1", "-q", "1", "-m", "15", a]),
}


class DockerSocket(http.client.HTTPConnection):
    def __init__(self, path="/var/run/docker.sock", timeout=30):
        super().__init__("localhost", timeout=timeout)
        self.sock_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.sock_path)


def docker(method, path, body):
    conn = DockerSocket()
    conn.request(method, path, json.dumps(body), {"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    if resp.status >= 300:
        raise RuntimeError(f"docker {path}: {resp.status} {data[:200]!r}")
    return data


def run(container, cmd):
    ex = json.loads(docker("POST", f"/containers/{container}/exec",
                           {"Cmd": cmd, "AttachStdout": True, "AttachStderr": True, "Tty": True}))
    out = docker("POST", f"/exec/{ex['Id']}/start", {"Detach": False, "Tty": True})
    text = out.decode(errors="replace").replace("\r\n", "\n")
    # drop harmless vtysh startup noise
    noise = ("% Can't open configuration file", "Configuration file[")
    hide = str(MGMT.network_address).rsplit(".", 1)[0] + "."   # e.g. "172.20.20."
    return "\n".join(l for l in text.split("\n")
                     if not l.startswith(noise) and hide not in l)


# Lab management network: not part of the simulated internet, hidden from students
MGMT = ipaddress.IPv4Network(os.environ.get("LG_HIDE_NET", "172.20.20.0/24"))


# Only digits, hex, ':', '.', '/' may reach a command line. This also rejects
# IPv6 scope IDs ("fe80::1%eth0"), which ipaddress accepts and keeps in str().
SAFE_ARG = re.compile(r"[0-9A-Fa-f:./]+")
# IPv6 forms that embed an IPv4 address the kernel may route as IPv4
EMBEDS_V4 = [ipaddress.IPv6Network("::ffff:0:0/96"),  # IPv4-mapped
             ipaddress.IPv6Network("::/96")]           # IPv4-compatible


def validate(kind, arg):
    arg = (arg or "").strip()
    if kind is None:
        return ""
    if kind == "optional-prefix":
        if not arg:
            return ""
        kind = "prefix"
    if not SAFE_ARG.fullmatch(arg):
        raise ValueError("not an IPv4/IPv6 address or prefix")
    clean = _validate(kind, arg)
    net = ipaddress.ip_network(clean, strict=False)
    if net.version == 6 and any(net.subnet_of(e) for e in EMBEDS_V4):
        raise ValueError("IPv4-mapped/compatible IPv6 addresses are not supported")
    if net.version == 4 and net.overlaps(MGMT):
        raise ValueError("that address is not part of the provider network")
    return clean


def _validate(kind, arg):
    if kind == "address":
        addr = ipaddress.ip_address(arg)
    elif kind == "prefix":  # address or prefix
        addr = ipaddress.ip_network(arg, strict=False) if "/" in arg else ipaddress.ip_address(arg)
    else:
        raise ValueError(kind)
    if getattr(addr, "scope_id", None):
        raise ValueError("scoped IPv6 addresses are not supported")
    return str(addr)


PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ISP Looking Glass</title><style>
body{{font:15px system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1d2330}}
header{{background:#16324f;color:#fff;padding:14px 20px}}
header h1{{margin:0;font-size:19px}} header p{{margin:4px 0 0;opacity:.8;font-size:13px}}
main{{max-width:980px;margin:20px auto;padding:0 16px}}
form{{background:#fff;border-radius:8px;padding:14px;display:flex;flex-wrap:wrap;gap:10px;align-items:end;
box-shadow:0 1px 3px rgba(0,0,0,.08)}}
label{{display:flex;flex-direction:column;font-size:12px;color:#556;gap:4px}}
select,input{{font:inherit;padding:7px 9px;border:1px solid #c8ccd4;border-radius:6px;min-width:150px}}
button{{font:inherit;padding:8px 18px;border:0;border-radius:6px;background:#1f6feb;color:#fff;cursor:pointer}}
pre{{background:#0d1117;color:#d1e4ff;padding:14px;border-radius:8px;overflow:auto;font-size:13px;line-height:1.4}}
.err{{background:#fde8e8;color:#8a1c1c;padding:10px 14px;border-radius:8px}}
.cmd{{font-size:12px;color:#667;margin:16px 0 4px}}
</style></head><body>
<header><h1>ISP Looking Glass</h1><p>Read-only view of the provider network (AS65000). Your peerings: 100.64.0.2 and 2001:db8:ffff:100::2</p></header>
<main><form method="get">
<label>Router<select name="router">{routers}</select></label>
<label>Query<select name="q">{queries}</select></label>
<label>Address / prefix<input name="arg" value="{arg}" placeholder="e.g. 192.0.2.0/24, 2001:db8:1::/48 or 100.64.0.2"></label>
<button>Run</button></form>{result}</main></body></html>"""


def options(items, selected):
    return "".join(
        f'<option value="{html.escape(k)}"{" selected" if k == selected else ""}>{html.escape(v)}</option>'
        for k, v in items)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        qs = parse_qs(urlparse(self.path).query)
        router = qs.get("router", [next(iter(ROUTERS))])[0]
        q = qs.get("q", ["summary"])[0]
        arg = qs.get("arg", [""])[0]
        result = ""
        if "q" in qs:
            try:
                if router not in ROUTERS or q not in QUERIES:
                    raise ValueError("unknown router or query")
                label, kind, build = QUERIES[q]
                clean = validate(kind, arg)
                cmd = build(clean)
                out = run(ROUTERS[router], cmd)
                shown = cmd[2] if cmd[0] == "vtysh" else " ".join(cmd)
                result = (f'<div class="cmd">{html.escape(router)}# {html.escape(shown)}</div>'
                          f"<pre>{html.escape(out) or '(no output)'}</pre>")
            except ValueError as e:
                result = f'<p class="err">Invalid input: {html.escape(str(e))}</p>'
            except Exception as e:  # noqa: BLE001
                result = f'<p class="err">Query failed: {html.escape(str(e))}</p>'
        body = PAGE.format(
            routers=options([(k, k) for k in ROUTERS], router),
            queries=options([(k, v[0]) for k, v in QUERIES.items()], q),
            arg=html.escape(arg), result=result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("lg:", fmt % args, flush=True)


if __name__ == "__main__":
    print(f"looking glass on :{PORT} for {ROUTERS}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
