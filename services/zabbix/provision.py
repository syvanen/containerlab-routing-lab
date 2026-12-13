#!/usr/bin/env python3
"""Pre-configure Zabbix for the course lab via the JSON-RPC API.

Idempotent: safe to run again. Stdlib only.
Usage: provision.py [http://172.20.20.102:8080]

What it creates
- Host group "Course Lab"
- Routers (out-of-band, SNMP via mgmt network): hq, factory, warehouse
    templates: Linux by SNMP (interfaces, CPU, memory, ICMP ping)
    (corporate monitoring only: the ISP router is not ours to poll)
- Service / site checks (in-band, across the routed network):
    erp, mes, wms, www, www-v6, web-shop, web-api -> ICMP + HTTP web scenario + trigger
    site-*, site-*-v6 (a PC per LAN, IPv4 and IPv6) -> ICMP
    *-v6 hosts are created disabled (IPv6 is course Lab 5, ipv6_live.py)
    dns -> external check dnscheck.sh (resolves erp.corp) + trigger
    internet-uplink -> external check uplink.sh (which provider, traceroute
      from the NOC probe) + trigger "Running on the backup ISP" (Lab 4)
- Business view (business apps, services/bizapp): HTTP agent item on
  http://<app>/metrics + dependent items (backlogs, ages, stock, peer reachability,
  IPv6 share) and triggers on erp, mes, wms, www
- Built-in "Zabbix server" host: "Linux by Zabbix agent" unlinked (no agent
  container in the lab), "Zabbix server health" kept
  Zabbix server sits on the HQ LAN (10.1.1.50, 2001:db8:1:1::50), so these
  checks fail when routing breaks - exactly what a NOC would see. How www
  looks from the internet is checked from outside by Gatus, not by Zabbix.
"""
import json
import sys
import time
import urllib.request

URL = (sys.argv[1] if len(sys.argv) > 1 else "http://172.20.20.102:8080").rstrip("/") + "/api_jsonrpc.php"
USER, PASSWORD = "Admin", "zabbix"
GROUP = "Course Lab"

ROUTERS = {
    "hq": "172.20.20.11",
    "factory": "172.20.20.12",
    "warehouse": "172.20.20.13",
}
WEB = {  # host: (data-plane ip, scenario name)
    "erp": ("10.1.1.10", "ERP"),
    "mes": ("10.1.2.10", "MES"),
    "wms": ("10.1.3.10", "WMS"),
    "www": ("192.0.2.80", "WWW"),
    "www-v6": ("2001:db8:1:80::80", "WWW IPv6"),
    "web-shop": ("203.0.113.10", "Carrier"),
    "web-api": ("198.51.100.10", "Supplier"),
}
SITES = {
    "site-hq": "10.1.1.11",
    "site-factory": "10.1.2.11",
    "site-warehouse": "10.1.3.11",
    "site-hq-v6": "2001:db8:1:1::11",
    "site-factory-v6": "2001:db8:1:2::11",
    "site-warehouse-v6": "2001:db8:1:3::11",
}
# IPv6 checks exist from the start but stay disabled until the routers run
# IPv6 (course Lab 5); scripts/ipv6-live.sh on enables them (services/zabbix/ipv6_live.py).
V6_HOSTS = [n for n in list(WEB) + list(SITES) if n.endswith("-v6")]
UPLINK_TARGET = "198.18.100.1"   # transit backbone loopback: "the internet"
DNS = ("dns", "10.1.1.53", "erp.corp")  # host, server, name to resolve
# "Linux by SNMP" already has the ICMP ping items in Zabbix 7.0; adding the
# "ICMP Ping" template too fails with a duplicate "icmpping" key.
ROUTER_TEMPLATES = [["Linux by SNMP", "Network Generic Device by SNMP"]]

_id = 0
TOKEN = None


def call(method, params, retries=1):
    global _id
    _id += 1
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": _id}).encode()
    headers = {"Content-Type": "application/json-rpc"}
    if TOKEN and method not in ("apiinfo.version", "user.login"):
        headers["Authorization"] = f"Bearer {TOKEN}"
    last = None
    for _ in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, body, headers), timeout=120) as r:  # template linking is slow
                resp = json.load(r)
            if "error" in resp:
                raise RuntimeError(f"{method}: {resp['error']}")
            return resp["result"]
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5)
    raise last


def wait_for_api():
    print(f"waiting for Zabbix API at {URL} ...")
    for _ in range(60):  # up to ~5 min while the DB schema loads
        try:
            print("Zabbix", call("apiinfo.version", {}))
            return
        except Exception:  # noqa: BLE001
            time.sleep(5)
    sys.exit("Zabbix API did not come up")


def template_ids():
    out = []
    for choices in ROUTER_TEMPLATES:
        for name in choices:
            r = call("template.get", {"filter": {"host": name}, "output": ["templateid"]})
            if r:
                out.append({"templateid": r[0]["templateid"]})
                break
        else:
            print(f"WARNING: none of the templates {choices} found")
    return out


def icmp_template():
    r = call("template.get", {"filter": {"host": "ICMP Ping"}, "output": ["templateid"]})
    return [{"templateid": r[0]["templateid"]}] if r else []


def group_id():
    r = call("hostgroup.get", {"filter": {"name": GROUP}, "output": ["groupid"]})
    if r:
        return r[0]["groupid"]
    return call("hostgroup.create", {"name": GROUP})["groupids"][0]


def ensure_host(name, interface, templates, gid, macros=None, status=0):
    r = call("host.get", {"filter": {"host": name}, "output": ["hostid"],
                          "selectInterfaces": ["interfaceid", "ip", "main"]})
    if r:
        hid = r[0]["hostid"]
        # keep addresses in sync with this file when the lab's addressing changes
        for i in r[0]["interfaces"]:
            if i["main"] == "1" and i["ip"] != interface["ip"]:
                call("hostinterface.update", {"interfaceid": i["interfaceid"], "ip": interface["ip"]})
                print(f"  ~ {name} address {i['ip']} -> {interface['ip']}")
        print(f"  = {name} exists")
        return hid
    params = {"host": name, "groups": [{"groupid": gid}], "interfaces": [interface], "templates": templates,
              "status": status}  # 1 = disabled
    if macros:
        params["macros"] = macros
    hid = call("host.create", params)["hostids"][0]
    print(f"  + {name}")
    return hid


def snmp_if(ip):
    return {"type": 2, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "161",
            "details": {"version": 2, "bulk": 1, "community": "{$SNMP_COMMUNITY}"}}


def plain_if(ip):  # only used as the address for ICMP / web checks
    return {"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}


def ensure_web(hostid, host, ip, scenario):
    if not call("httptest.get", {"hostids": hostid, "filter": {"name": scenario}, "output": ["httptestid"]}):
        call("httptest.create", {
            "name": scenario, "hostid": hostid, "delay": "30s", "retries": 1,
            "steps": [{"name": "home", "no": 1, "url": f"http://{url_host(ip)}/", "status_codes": "200", "timeout": "5s"}],
        })
        print(f"  + web scenario {scenario}")
    desc = f"{scenario} web service is DOWN"
    if not call("trigger.get", {"hostids": hostid, "filter": {"description": desc}, "output": ["triggerid"]}):
        call("trigger.create", {"description": desc, "priority": 4,
                                "expression": f"last(/{host}/web.test.fail[{scenario}])<>0"})
        print(f"  + trigger '{desc}'")


def url_host(ip):
    return f"[{ip}]" if ":" in ip else ip


def ensure_dns_check(hostid, host, server, name):
    key = f"dnscheck.sh[{server},{name}]"
    if not call("item.get", {"hostids": hostid, "filter": {"key_": key}, "output": ["itemid"]}):
        ifid = call("hostinterface.get", {"hostids": hostid, "output": ["interfaceid"]})[0]["interfaceid"]
        call("item.create", {"name": f"DNS {server} resolves {name}", "key_": key, "hostid": hostid,
                             "type": 10, "value_type": 3, "delay": "30s", "interfaceid": ifid})
        print(f"  + item {key}")
    desc = f"Internal DNS {server} does not resolve {name}"
    if not call("trigger.get", {"hostids": hostid, "filter": {"description": desc}, "output": ["triggerid"]}):
        call("trigger.create", {"description": desc, "priority": 4,
                                "expression": f"last(/{host}/{key})=0"})
        print(f"  + trigger '{desc}'")


def ensure_uplink_check(hostid, host, target):
    key = f"uplink.sh[{target}]"
    if not call("item.get", {"hostids": hostid, "filter": {"key_": key}, "output": ["itemid"]}):
        ifid = call("hostinterface.get", {"hostids": hostid, "output": ["interfaceid"]})[0]["interfaceid"]
        call("item.create", {"name": "Internet uplink in use (1 = isp via HQ, 2 = isp2 via Factory, 0 = none)",
                             "key_": key, "hostid": hostid, "type": 10, "value_type": 3,
                             "delay": "15s", "interfaceid": ifid})
        print(f"  + item {key}")
    desc = "Running on the backup ISP (internet traffic leaves via Factory / isp2)"
    if not call("trigger.get", {"hostids": hostid, "filter": {"description": desc}, "output": ["triggerid"]}):
        call("trigger.create", {"description": desc, "priority": 2,
                                "expression": f"last(/{host}/{key})=2"})
        print(f"  + trigger '{desc}'")


def quiet_self_monitoring():
    """The built-in "Zabbix server" host expects an agent on 127.0.0.1:10050 that
    the lab does not run. Unlink and clear the agent template (its "agent is not
    available" problem goes with it); keep "Zabbix server health" (internal items)."""
    r = call("host.get", {"filter": {"host": "Zabbix server"}, "output": ["hostid"],
                          "selectParentTemplates": ["templateid", "host"]})
    if not r:
        return
    agent = [t for t in r[0]["parentTemplates"] if t["host"] == "Linux by Zabbix agent"]
    if agent:
        call("host.update", {"hostid": r[0]["hostid"],
                             "templates_clear": [{"templateid": agent[0]["templateid"]}]})
        print("  - Zabbix server: unlinked 'Linux by Zabbix agent' (no agent in the lab)")


# Business metrics: host -> [(key, name, JSONPath, value_type 0=float 3=int)]
def _peer(p):
    return [(f"biz.peer.ok[{p}]", f"Can reach {p}", f"$.peers.{p}.ok", 3),
            (f"biz.peer.queued[{p}]", f"Messages queued for {p}", f"$.peers.{p}.queued", 3),
            (f"biz.peer.last_ok_age[{p}]", f"Seconds since {p} last answered", f"$.peers.{p}.last_ok_age", 3)]


_V6 = [("biz.ipv6_share", "Share of requests over IPv6", "$.http.ipv6_share", 0)]
BIZ = {
    "erp": [(f"biz.orders[{s}]", f"Orders {s}", f"$.app.orders.{s}", 3)
            for s in ("new", "backorder", "released")]
    + [("biz.oldest_backorder_age", "Oldest backorder age (s)", "$.app.oldest_backorder_age", 3),
       ("biz.oldest_released_age", "Oldest released, unshipped order age (s)", "$.app.oldest_released_age", 3),
       ("biz.production[planned]", "Production orders planned", "$.app.production_orders.planned", 3),
       ("biz.production[started]", "Production orders in production", "$.app.production_orders.started", 3)]
    + [(f"biz.stock[{m}]", f"Stock {m} (warehouse, as ERP sees it)", f"$.app.stock['{m}']", 3)
       for m in ("Product-A", "Product-B", "Product-C")]
    + _peer("www") + _peer("wms") + _V6,
    "mes": [("biz.wip", "Batches in production", "$.app.wip", 3),
            ("biz.units", "Units built", "$.app.units", 3)]
    + _peer("erp") + _peer("wms") + _peer("supplier") + _V6,
    "wms": [(f"biz.stock[{m}]", f"Stock {m}", f"$.app.stock['{m}']", 3) for m in ("Product-A", "Product-B", "Product-C")]
    + [("biz.picks_waiting", "Orders being picked / packed", "$.app.picks_waiting", 3),
       ("biz.oldest_pick_age", "Oldest pick age (s)", "$.app.oldest_pick_age", 3)]
    + _peer("erp") + _peer("carrier") + _V6,
    "www": [("biz.pending", "Web orders waiting for ERP", "$.app.pending", 3),
            ("biz.oldest_pending_age", "Oldest web order waiting (s)", "$.app.oldest_pending_age", 3)] + _V6,
}
BIZ_TRIGGERS = [  # (host, description, expression template, priority)
    ("erp", "Web orders not imported from www for 5 min", "last(/{h}/biz.peer.last_ok_age[www])>300", 4),
    ("erp", "Customer orders waiting for stock over 5 min", "last(/{h}/biz.oldest_backorder_age)>300", 3),
    ("erp", "Orders not shipped within a working day (10 min)", "last(/{h}/biz.oldest_released_age)>600", 3),
    ("mes", "Factory cannot deliver to the Warehouse (wms unreachable 2 min)", "max(/{h}/biz.peer.ok[wms],2m)=0", 4),
    ("mes", "Factory cannot reach ERP for 2 min (production stops)", "max(/{h}/biz.peer.ok[erp],2m)=0", 4),
    ("wms", "Warehouse cannot report to ERP for 2 min", "max(/{h}/biz.peer.ok[erp],2m)=0", 4),
    ("wms", "Warehouse cannot book the carrier for 2 min", "max(/{h}/biz.peer.ok[carrier],2m)=0", 3),
]


def ensure_biz(hostid, host, ip):
    r = call("item.get", {"hostids": hostid, "filter": {"key_": "biz.metrics"}, "output": ["itemid"]})
    if r:
        master = r[0]["itemid"]
    else:
        master = call("item.create", {"name": "Business metrics (JSON)", "key_": "biz.metrics", "hostid": hostid,
                                      "type": 19, "url": f"http://{url_host(ip)}/metrics", "value_type": 4,
                                      "delay": "30s", "history": "1d", "timeout": "5s"})["itemids"][0]
        print(f"  + {host}: business metrics item")
    have = {i["key_"] for i in call("item.get", {"hostids": hostid, "output": ["key_"], "search": {"key_": "biz."}})}
    new = [{"name": name, "key_": key, "hostid": hostid, "type": 18, "master_itemid": master,
            "value_type": vt, "preprocessing": [{"type": 12, "params": path,
                                                 "error_handler": 0, "error_handler_params": ""}]}
           for key, name, path, vt in BIZ[host] if key not in have]
    if new:
        call("item.create", new)
        print(f"  + {host}: {len(new)} business items")
    for h, desc, expr, prio in BIZ_TRIGGERS:
        if h == host and not call("trigger.get", {"hostids": hostid, "filter": {"description": desc},
                                                  "output": ["triggerid"]}):
            call("trigger.create", {"description": desc, "priority": prio, "expression": expr.format(h=host)})
            print(f"  + trigger '{desc}'")


def discover_now(hostids):
    """Run interface discovery immediately instead of waiting up to 1 h."""
    rules = call("discoveryrule.get", {"hostids": hostids, "output": ["itemid"]})
    if rules:
        try:
            call("task.create", [{"type": 6, "request": {"itemid": r["itemid"]}} for r in rules])
            print(f"  scheduled {len(rules)} discovery rules to run now")
        except Exception as e:  # noqa: BLE001
            print(f"  (could not force discovery: {e})")


def main():
    global TOKEN
    wait_for_api()
    TOKEN = call("user.login", {"username": USER, "password": PASSWORD}, retries=12)
    gid = group_id()
    tpl_router, tpl_icmp = template_ids(), icmp_template()

    print("routers (SNMP, out-of-band):")
    rids = [ensure_host(n, snmp_if(ip), tpl_router, gid,
                        macros=[{"macro": "{$SNMP_COMMUNITY}", "value": "public"}])
            for n, ip in ROUTERS.items()]

    print("services (in-band):")
    for n, (ip, scen) in WEB.items():
        hid = ensure_host(n, plain_if(ip), tpl_icmp, gid, status=int(n in V6_HOSTS))
        ensure_web(hid, n, ip, scen)
        if n in BIZ:
            ensure_biz(hid, n, ip)

    print("sites (in-band):")
    for n, ip in SITES.items():
        ensure_host(n, plain_if(ip), tpl_icmp, gid, status=int(n in V6_HOSTS))

    print("dns (in-band):")
    host, server, name = DNS
    hid = ensure_host(host, plain_if(server), tpl_icmp, gid)
    ensure_dns_check(hid, host, server, name)

    print("internet uplink (in-band):")
    hid = ensure_host("internet-uplink", plain_if(UPLINK_TARGET), tpl_icmp, gid)
    ensure_uplink_check(hid, "internet-uplink", UPLINK_TARGET)

    print("zabbix self-monitoring:")
    quiet_self_monitoring()

    discover_now(rids)
    print("done - open Zabbix: Monitoring > Problems / Latest data, group 'Course Lab'")


if __name__ == "__main__":
    main()
