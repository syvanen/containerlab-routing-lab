---
title: "Start state and Lab 1 (OSPF)"
duration: 45m
---

The company runs three sites: [HQ][hq], the [factory][factory]
and the [distribution warehouse][warehouse]. Today everything works, but
badly: static routes follow the old chain HQ - Factory - Warehouse.

**Send** types a block's lines into the node's terminal, one by one. Click
a node name to find it on the canvas.

Each router has one terminal, and you may have left it anywhere: the shell,
the router CLI (vtysh) or config mode. So router blocks start with a few
lines that bring the terminal to a known place:

- `vtysh` + `end`: you end up at the router CLI prompt (`hq#`).
- `vtysh` + `end` + `exit`: you end up in the router's Linux shell.

One of them may answer "Unknown command" or similar: that is expected.

[hq]: node:hq
[factory]: node:factory
[warehouse]: node:warehouse
[pc-wh1]: node:pc-wh1

## Look at the start state

Which way does a [warehouse PC][pc-wh1] reach the HQ intranet server?

```sh terminal=pc-wh1
traceroute -n -w 1 -q 1 10.1.1.10
```

The direct HQ - Warehouse link: is it up, and does it carry any traffic?
Send these twice, a minute apart, and compare the packet counters: HQ eth2
and Warehouse eth1 are the two ends of that link.

```frr terminal=hq
vtysh
end
show interface eth2
```

```frr terminal=warehouse
vtysh
end
show interface eth1
```

Question: what would you have to change, on which routers, to use the
direct link with static routes? What happens when it fails?

## Read the routing tables

The static routes of each router:

```frr terminal=hq
vtysh
end
show ip route static
```

```frr terminal=factory
vtysh
end
show ip route static
```

```frr terminal=warehouse
vtysh
end
show ip route static
```

## Break it: static routing is fragile

Before you fix anything, see what a single failure does today. Start a
continuous ping from the warehouse PC to HQ and leave it running (stop it
with Ctrl+C in that terminal before you send other warehouse PC blocks):

```sh terminal=pc-wh1
ping 10.1.1.10
```

Now cut the link between HQ and the factory for 30 seconds. The block
brings it back by itself, so you can send it as often as you like:

```sh terminal=hq
vtysh
end
exit
ip link set eth1 down; echo "HQ-Factory DOWN for 30 s"; sleep 30; ip link set eth1 up; echo "HQ-Factory back UP"
```

Watch the ping: the direct HQ - Warehouse link stays up the whole time, so
why does the warehouse lose HQ? Which other sites lose HQ and the internet?
Check Zabbix (port 8080) and the "biz." items: which orders stop, and where
do they pile up? LABS.md ("Break it") has a second failure to try and the
questions for your incident ticket.

## Configure OSPF

Build Lab 1 from the LABS.md tasks in each router's CLI. This opens HQ's
CLI and shows its current config; the OSPF part is yours to write.

```frr terminal=hq
vtysh
end
show running-config
```

Do the same on [factory][factory] and [warehouse][warehouse].

## Verify

Neighbours and OSPF routes, router by router:

```frr terminal=hq
vtysh
end
show ip ospf neighbor
show ip route ospf
```

```frr terminal=factory
vtysh
end
show ip ospf neighbor
show ip route ospf
```

```frr terminal=warehouse
vtysh
end
show ip ospf neighbor
show ip route ospf
```

And the warehouse path again. Did it change the way you expected?

```sh terminal=pc-wh1
traceroute -n -w 1 -q 1 10.1.1.10
```

Now break HQ - Factory again, exactly as before. Start the continuous ping
again (stop it with Ctrl+C before you send other warehouse PC blocks):

```sh terminal=pc-wh1
ping 10.1.1.10
```

Send the break as often as you like: how many pings are lost now?

```sh terminal=hq
vtysh
end
exit
ip link set eth1 down; echo "HQ-Factory DOWN for 30 s"; sleep 30; ip link set eth1 up; echo "HQ-Factory back UP"
```

Not sure you are done? Ask the routers. The check only reads their state
and prints OK, or a HINT where something is still missing:

```sh terminal=hq
vtysh
end
exit
python3 /checks/check.py lab1
```

```sh terminal=factory
vtysh
end
exit
python3 /checks/check.py lab1
```

```sh terminal=warehouse
vtysh
end
exit
python3 /checks/check.py lab1
```

Check Zabbix (port 8080): the HQ eth2 / Warehouse eth1 traffic graphs should
come alive.
