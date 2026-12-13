#!/usr/bin/env python3
"""Self-check for students, run on a router: python3 /checks/check.py lab1

Prints OK / HINT lines about outcomes (neighbours, routes, paths). It reads
the router's state only and never changes anything.
"""
import json
import socket
import subprocess
import sys

# What the README asks for, per router: router-id, WAN links (interface ->
# neighbour router-id), passive interfaces, prefixes learned from the others.
SITES = {
    "hq": {"rid": "10.255.0.1", "wan": {"eth1": "10.255.0.2", "eth2": "10.255.0.3"},
           "passive": ["eth4", "eth5"],
           "learn": {"10.1.2.0/24": "eth1", "10.1.3.0/24": "eth2"}},
    "factory": {"rid": "10.255.0.2", "wan": {"eth1": "10.255.0.1", "eth2": "10.255.0.3"},
                "passive": ["eth3"],
                "learn": {"10.1.1.0/24": "eth1", "10.1.3.0/24": "eth2",
                          "192.0.2.64/27": "eth1", "0.0.0.0/0": "eth1"}},
    "warehouse": {"rid": "10.255.0.3", "wan": {"eth1": "10.255.0.1", "eth2": "10.255.0.2"},
                  "passive": ["eth3"],
                  "learn": {"10.1.1.0/24": "eth1", "10.1.2.0/24": "eth2",
                            "192.0.2.64/27": "eth1", "0.0.0.0/0": "eth1"}},
}
NAMES = {"10.255.0.1": "hq", "10.255.0.2": "factory", "10.255.0.3": "warehouse"}

problems = 0


def vtysh(cmd):
    out = subprocess.run(["vtysh", "-c", cmd], capture_output=True, text=True).stdout
    try:
        return json.loads(out or "{}")
    except ValueError:
        return {}


def ok(msg):
    print("OK    " + msg)


def hint(msg):
    global problems
    problems += 1
    print("HINT  " + msg)


def lab1(me, site):
    ospf = vtysh("show ip ospf json")
    if not ospf.get("routerId"):
        hint("OSPF is not running on %s yet (Lab 1 task 1)" % me)
        return
    if ospf["routerId"] == site["rid"]:
        ok("router-id %s" % site["rid"])
    else:
        hint("router-id is %s, the task asks for %s" % (ospf["routerId"], site["rid"]))

    nbrs = vtysh("show ip ospf neighbor json").get("neighbors", {})
    for ifname, rid in site["wan"].items():
        states = [n.get("nbrState", "") for n in nbrs.get(rid, [])]
        if any(s.startswith("Full") for s in states):
            ok("neighbour %s (%s) is Full on %s" % (NAMES[rid], rid, ifname))
        elif states:
            hint("neighbour %s is %s, not Full: wait a few seconds, or compare "
                 "area, network type and MTU on both ends" % (NAMES[rid], states[0]))
        else:
            hint("no OSPF neighbour on %s (towards %s): is that link in area 0 "
                 "on both ends?" % (ifname, NAMES[rid]))

    ifaces = vtysh("show ip ospf interface json").get("interfaces", {})
    for ifname in site["passive"]:
        i = ifaces.get(ifname)
        if i is None:
            hint("%s is not in OSPF, so its network is not advertised (task 2)" % ifname)
        elif i.get("timerPassiveIface"):
            ok("%s is in OSPF and passive" % ifname)
        else:
            hint("%s sends OSPF hellos into a LAN: make it passive (task 2)" % ifname)

    routes = vtysh("show ip route json")
    for prefix, want_if in site["learn"].items():
        best = [r for r in routes.get(prefix, []) if r.get("selected")]
        if not best:
            what = "a default route (task 3)" if prefix == "0.0.0.0/0" else prefix
            hint("no route to %s: if the neighbours just came up, wait 10 s "
                 "and check again" % what)
            continue
        r = best[0]
        via = ",".join(n.get("interfaceName", "?") for n in r.get("nexthops", []))
        if r.get("protocol") != "ospf":
            hint("%s still uses a %s route: task 4"
                 % (prefix, r.get("protocol")))
        elif want_if not in via.split(","):
            hint("%s is learned by OSPF but leaves via %s: check the costs and "
                 "the links" % (prefix, via))
        else:
            ok("%s via OSPF, out %s" % (prefix, via))


def main():
    lab = sys.argv[1] if len(sys.argv) > 1 else "lab1"
    me = socket.gethostname()
    site = SITES.get(me)
    if site is None or lab != "lab1":
        print("usage: run on hq, factory or warehouse: check.py lab1")
        return 1
    lab1(me, site)
    print("%s: %s" % (me, "all good" if not problems else "%d hint(s)" % problems))
    return 0


if __name__ == "__main__":
    sys.exit(main())
