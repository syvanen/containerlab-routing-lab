# Routing lab: from static to OSPF + BGP

A [containerlab](https://containerlab.dev) lab for learning routing step by
step: a company network that runs on static routes is moved to OSPF, eBGP to
an ISP, a second ISP with primary/backup and IPv6, with a small multi-AS
internet, Zabbix monitoring, a looking glass and real application traffic.
All routers are FRR. Reference solutions are not part of this repository.

## Running it

Needs a Linux host: a fresh Ubuntu 26.04 LTS or Debian 13, amd64 or arm64
(the lab runs on an Ubuntu 26.04 arm64 VM, 8 vCPU, 4 GB RAM; every image is
multi-arch). From a clone of this repository:

```
sudo ./setup-host.sh  # Docker, containerlab, API server, web UI, Edgeshark
                      # (official installers, pinned versions; safe to re-run)
# log out and back in (new groups), then:
./start-lab.sh        # deploys course.clab.yml and waits until Zabbix is ready
```

`setup-host.sh` adds you to the `docker`, `clab_admins` and `clab_api`
groups; the web UI signs in with your Linux user and password. Link capture
opens Wireshark in the browser; the script's last lines show how to use
Wireshark on a Mac instead.

Or from the containerlab web UI, without a clone: import this repository
from GitHub (`https://github.com/syvanen/containerlab-routing-lab`) as a
new lab, then deploy it there. The topology file name `course.clab.yml`
matches the lab name `course`; keep it that way, the web UI relies on it
(link capture). `course.clab.md` is the lab guide in the UI's Guide tab.

License: code under MIT (`LICENSE`), text and docs under CC BY-SA 4.0
(`LICENSE-docs`).

## Web pages

Replace `<host>` with the lab host's address (`localhost` on the host itself).

| What | URL | Notes |
|------|-----|-------|
| containerlab web UI | https://\<host\>:3001 | topology, terminals, lab guide, link capture; log in with your Linux user (self-signed certificate) |
| Zabbix (NOC monitoring) | http://\<host\>:8080 | Admin / zabbix |
| Looking glass (ISP routers) | http://\<host\>:8081 | read-only BGP view of isp, isp2, transit |
| Uptime monitor (Gatus) | http://\<host\>:8082 | the outside view from the cloud |
| Edgeshark | http://\<host\>:5001 | packet capture backend used by the web UI |

## The story

**The company** makes three products: Product-A for consumers, Product-B
and Product-C for professional customers. The **Factory** builds them to
stock on three lines (assembly, electronics, final test). The **Warehouse** stores and
ships them. **HQ** runs sales, purchasing and finance on the ERP, and the
public web shop runs in HQ's DMZ.

How an order travels (all of it is real traffic in the lab, see "The
business at work" below):

1. Consumers and dealers order in the web shop (www); HQ sales keys in B2B
   orders from business customers. ERP pulls new web orders
   from www.
2. ERP checks stock. In stock: the order is released to the Warehouse (wms).
   Not in stock: backorder, and ERP plans production.
3. The Factory (mes) picks up production orders, buys components from the
   supplier, builds the batch and trucks it to the Warehouse.
4. The Warehouse picks and packs, books the carrier and reports
   the shipment to ERP.

The company grew site by site. HQ was first connected to the Factory, then the
Factory to the Warehouse, and static routes were added along that chain.
Later a direct HQ-Warehouse point-to-point link was installed... and nobody
ever updated the routing. It is up, addressed, and carries no traffic.

```
  cloud (AS65200) ------ transit (AS65100)     --- transit
  carrier, supplier \     /            \         === peering
         \\              /              \
       isp (AS65000) ========== isp2 (AS65002) --- customers
         |                                |
         | Lab 3                          | Lab 4
 HQ LAN -- HQ ------------------------ Factory -- Factory LAN (mes)
 erp, dns,  |  \                       /           factory
 NOC       DMZ  \.... Warehouse ------/
          (www)  p2p,   |  distribution
                 unused Warehouse LAN (wms)
```

## Course path

| Lab | Topic | You configure |
|-----|-------|---------------|
| 1 | OSPF: replace the statics, take the unused HQ-Warehouse link into use | hq, factory, warehouse |
| 2 | Failures: break links, watch OSPF reconverge and what users notice | nothing (break and observe) |
| 3 | eBGP from HQ to the ISP | hq |
| 4 | A second ISP on Factory: iBGP, primary/backup, failover | factory, hq |
| 5 | IPv6 for the whole network | routers only |

The network starts **IPv4-only on the routers**. Everything else (PCs,
servers, DNS, Zabbix) is already prepared for IPv6, so Lab 5 is pure routing
work. The IPv6 column below is the addressing plan for Lab 5.

| Link / LAN                     | IPv4           | IPv6 (Lab 5)          | Used in start state |
|--------------------------------|----------------|-----------------------|---------------------|
| HQ eth1 - Factory eth1         | 10.0.12.0/30   | 2001:db8:1:ff12::/64  | yes |
| Factory eth2 - Warehouse eth2  | 10.0.23.0/30   | 2001:db8:1:ff23::/64  | yes |
| HQ eth2 - Warehouse eth1 (p2p) | 10.0.13.0/30   | 2001:db8:1:ff13::/64  | **no** |
| HQ eth3 - isp eth1             | 100.64.0.0/30 (isp .1, HQ .2) | 2001:db8:ffff:100::/64 (isp ::1, HQ ::2) | yes |
| Factory eth4 - isp2 eth1 (Lab 4) | 100.64.0.4/30 (isp2 .5, Factory .6) | 2001:db8:2:100::/64 (isp2 ::1, Factory ::2) | no |
| Loopbacks (`lo`)               | HQ 10.255.0.1, Factory 10.255.0.2, Warehouse 10.255.0.3 | 2001:db8:1:ffff::1, ::2, ::3 (/128) | |
| HQ LAN                         | 10.1.1.0/24    | 2001:db8:1:1::/64     | |
| DMZ (HQ eth5)                  | 192.0.2.64/27 (HQ .65) | 2001:db8:1:80::/64 | |
| Factory LAN                    | 10.1.2.0/24    | 2001:db8:1:2::/64     | |
| Warehouse LAN                  | 10.1.3.0/24    | 2001:db8:1:3::/64     | |
| Internet: carrier / supplier (cloud) | 203.0.113.0/24, 198.51.100.0/24 | 2001:db8:200::/48 | |

On the LANs the gateway is `.1` / `::1`, and a host's IPv6 address ends like
its IPv4 address (pc-wh1 is 10.1.3.11 and 2001:db8:1:3::11).

| Host / server | Site | Address (IPv4 / IPv6 host part) | Name |
|---------------|------|----------------------------------|------|
| pc-hq1/2      | HQ        | .11-.12 | |
| erp           | HQ        | .10 | erp.corp |
| dns           | HQ        | .53 | dns.corp (internal DNS for zone `corp`) |
| www           | DMZ       | 192.0.2.80, 2001:db8:1:80::80 | www.corp (public web site) |
| zbx-server    | HQ        | .50 | noc-probe.corp (Zabbix, in-band checks) |
| pc-factory1-3 | Factory   | .11-.13 | |
| mes           | Factory   | .10 | mes.corp |
| pc-wh1/2      | Warehouse | .11-.12 | |
| wms           | Warehouse | .10 | wms.corp |

All hosts use dns.corp (10.1.1.53) with search domain `corp`, so `curl http://erp/`
works from any PC.

| Router    | Login |
|-----------|-------|
| hq        | `docker exec -it clab-course-hq vtysh` |
| factory   | `docker exec -it clab-course-factory vtysh` |
| warehouse | `docker exec -it clab-course-warehouse vtysh` |
| isp, isp2, transit, cloud | **not yours** - use the looking glass, http://localhost:8081 |

Hosts: `docker exec -it clab-course-pc-wh1 bash`.

All routers run FRR (Cisco-like CLI), so the lab runs the same on x86 servers,
Codespaces and Apple Silicon Macs. They boot straight into the static start state.

## Internet edge: public addresses, PAT, DMZ and the firewall

The company's internal IPv4 space is 10.1.0.0/16. The company owns the public block **192.0.2.0/24** and
**2001:db8:1::/48**. HQ is the edge (pre-configured, not a task):

- **PAT**: everybody inside leaves as **192.0.2.1** (on HQ's `lo`) via HQ's
  uplink, or as **192.0.2.2** (on Factory's `lo`) via Factory's uplink (Lab 4).
- **DMZ**: public servers sit on their own segment behind HQ (eth5) and
  carry **real public addresses**: www is 192.0.2.80 and 2001:db8:1:80::80.
  No NAT, so inside users and the internet use the same address.
- **IPv6 has no NAT** anywhere: hosts use their global addresses.
- A **stateful zone firewall** on HQ (and on Factory for its uplink), same
  rules for IPv4 and IPv6. Zones go by address: inside = company addresses,
  DMZ = 192.0.2.64/27 and 2001:db8:1:80::/64, internet = everything else.

| From -> to          | Allowed |
|---------------------|---------|
| inside -> anywhere  | everything |
| internet -> DMZ     | TCP 80/443 (web) |
| internet -> inside  | nothing |
| DMZ -> internet     | everything |
| DMZ -> inside       | only DNS to dns.corp (a "pinhole") |
| replies, ICMP       | always |

NAT and firewall live in the Linux kernel (nftables), not in FRR:
`docker exec clab-course-hq nft list ruleset` (rules in /etc/edge-common.nft). The `counter drop` lines show
how many packets each zone rule has dropped.

Questions: why does a DMZ exist at all, when the firewall could also protect
www on the HQ LAN? (Think: what can an attacker who owns www reach in each
case?) Why does the DMZ need the DNS pinhole?

## The internet, its looking glasses and the uptime monitor

The internet is run by the instructor: four independent networks.

| Network | AS | Role | Prefixes |
|---------|----|------|----------|
| isp     | 65000 | your ISP at HQ (Lab 3) | 198.18.0.0/24, 2001:db8:ffff::/48 |
| isp2    | 65002 | second ISP, at Factory (Lab 4); broadband customers | 198.18.2.0/24, 2001:db8:2::/48 |
| transit | 65100 | backbone, sells transit to isp and isp2 | 198.18.100.0/24, 2001:db8:100::/48 |
| cloud   | 65200 | hosting: carrier, supplier, uptime monitor; buys transit, peers with isp | 198.18.200.0/24, 203.0.113.0/24, 198.51.100.0/24, 2001:db8:200::/48 |

isp and isp2 also peer with each other directly, and isp peers with cloud. Like real providers, isp,
isp2 and transit give you only a read-only **looking glass**
(http://localhost:8081, pick the router): BGP summary, BGP tables (IPv4 and
IPv6), route lookup, routes received/accepted/advertised for your sessions,
RIB, ping and traceroute from that network. No config access.

What isp has already set up:
- Static routes for 192.0.2.0/24 and 2001:db8:1::/48 towards you, with
  distance 250.
- Two BGP sessions to you, waiting: IPv4 to 100.64.0.2 (Lab 3) and IPv6 to
  2001:db8:ffff:100::2 (Lab 5), AS65000 -> AS65001. It accepts only your public
  space: exactly 192.0.2.0/24 and 2001:db8:1::/48.
- It will send you a default route plus the internet's routes (a small "full
  table").

The cloud hosts an **uptime monitor** (Gatus, http://localhost:8082) that
checks your public services from the internet: www over IPv4 and IPv6, and
pings to 192.0.2.1 and 192.0.2.2. The IPv6 check stays red until Lab 5, the
192.0.2.2 ping until Lab 4. That is how your customers see you.

## Start state: it works, but badly

Everything is reachable with static routes. Investigate:

- `docker exec clab-course-pc-wh1 traceroute -n 10.1.1.10`
  -> Warehouse -> Factory -> HQ, even though a direct link exists
- From HQ: `ping 10.0.13.2` works, so the p2p link is healthy
- `show interface eth2` on HQ: counters stay flat under traffic
- Zabbix: HQ eth2 / Warehouse eth1 traffic graphs stay at zero

Question: what would you have to change, on which routers, to use the p2p
link with statics? What happens when it fails?

## Lab 1 - OSPF between HQ, Factory and Warehouse

1. OSPF area 0 on all three WAN links; router-ids 10.255.0.1/2/3.
2. Advertise the site LANs and HQ's DMZ (192.0.2.64/27); LAN and DMZ
   interfaces passive.
3. HQ originates a default route into OSPF (HQ keeps its static default to
   the ISP until Lab 3).
4. Remove the static routes on Factory and Warehouse and the internal ones on HQ.
5. Verify: `show ip ospf neighbor`, `show ip route ospf`. Warehouse -> HQ
   traceroute now uses the p2p link; its Zabbix graph lights up.

## Lab 2 - Failures: does OSPF really help?

Break links and watch. Shut an interface on a router (`interface eth1` /
`shutdown` in vtysh, or `ip link set eth1 down` in the container); start a
`ping` from a PC first so you can count lost packets.

1. Before Lab 1 (`./apply-config.sh start` resets): shut HQ eth1 (to Factory).
   Which sites lose HQ and the internet? Why, when a working path still
   exists? Which problems appear in Zabbix, in what order?
   What does the business lose (look at the "biz." items: which orders
   stop, where do they pile up)? Write the incident ticket, in business
   words first.
2. Still before Lab 1: shut Factory eth2 (to Warehouse) for 5 minutes. How
   many orders are stuck, and where? Bring it back: how long until the
   backlog has drained?
3. With OSPF: repeat 1 and 2. How many pings were lost? Did any orders pile
   up? How long until Zabbix was green again?
4. Shut the HQ-Warehouse p2p link, then Factory-Warehouse. Which sites stay
   reachable? Draw the paths.
5. Find the dead-interval and hello-interval (`show ip ospf interface`).
   What decides how long an outage lasts when a link fails silently (no
   carrier loss)?

## Lab 3 - eBGP to the ISP (configure HQ only)

1. Configure BGP on HQ: AS65001, neighbor 100.64.0.1 remote-as 65000.
2. Announce your public block 192.0.2.0/24 (look at HQ's existing static
   routes; find out what `network` needs before it announces anything).
   FRR will not send or accept any eBGP routes until you attach a route-map
   in **both** directions. Find out how you notice that, before fixing it.
3. Verify on HQ: session Established; default + ISP prefixes received.
4. Verify from the **looking glass**:
   - BGP summary: session Established
   - "Routes accepted from neighbor": 192.0.2.0/24 from 100.64.0.2
   - Route lookup 192.0.2.0/24: best path is now BGP, not the static
   - Traceroute from ISP to 192.0.2.80 stops right after HQ, although Gatus
     shows www as up. Why? (Hint: what does a traceroute send, and what does
     `nft list ruleset` on HQ allow in?)
5. Remove the static default on HQ. Everything must still work (Gatus stays
   green).
6. Experiment: announce 10.1.0.0/16 too. Compare "received" vs "accepted"
   in the looking glass. Why does the ISP drop it?

## Lab 4 - A second ISP on Factory (configure factory and hq)

The company buys a second uplink from **isp2** (AS65002) at the Factory. isp
stays the primary provider, isp2 is the backup: in both directions, normal
traffic uses isp, and isp2 only carries traffic when isp is gone.

isp2 waits for you on Factory eth4: IPv4 session to 100.64.0.6 from
100.64.0.5 (IPv6 2001:db8:2:100::1 to ::2 in Lab 5). It accepts exactly
192.0.2.0/24 (and 2001:db8:1::/48) and sends a default route plus the internet's routes.
Factory already has its edge firewall and PAT address 192.0.2.2 (`lo`).

Both providers publish the same customer guide (ASN = 65000 for isp, 65002 for isp2):

| Community | Effect inside the provider |
|-----------|----------------------------|
| ASN:80    | local-preference 80 for your route |
| ASN:120   | local-preference 120 for your route |
| ASN:2001 / 2002 / 2003 | prepend ASN 1 / 2 / 3 times towards peers and transit |
| ASN:2009  | do not announce your route to peers and transit |
| 65535:0   | graceful shutdown: local-preference 0 |

| Provider local-preference | Value |
|---------------------------|-------|
| customer routes | 200 |
| peer routes     | 150 |
| transit routes  | 100 |

Tasks:
1. Address Factory eth4. Put all three loopbacks (`lo`, 10.255.0.x) and the
   PAT addresses 192.0.2.1 (HQ) and 192.0.2.2 (Factory) into OSPF.
2. iBGP between HQ and Factory, between the loopbacks. Why loopbacks and not
   the link addresses?
3. eBGP Factory - isp2 with route-maps in both directions; announce
   192.0.2.0/24 from Factory too.
4. Outbound: all internet traffic leaves via isp while it works. Check with
   traceroute from a Factory PC. How do the inside routers learn which exit
   to use?
5. Inbound, step A: make isp2's path less attractive with AS-path
   prepending only. Check in the looking glasses (isp, isp2, transit) and with
   traceroute from the internet side (looking glass on isp2 / transit) to
   192.0.2.80. Which networks still send traffic to you via isp2? Why?
6. Inbound, step B: use the customer guide instead. Where does your route
   via isp2 still show up, and where not?
7. Failover: shut HQ eth3, measure with `ping -i 0.2` how long traffic is
   lost in both directions, then restore. The trainer will also break the
   uplink "silently" (the link stays up). What decides the outage time then?
8. Planned maintenance: move traffic off isp before "work on the HQ uplink"
   without dropping the session first.
9. Bonus: BFD on both uplinks. What changes in task 7?

## Lab 5 - IPv6 for the whole network (routers only)

PCs, servers, DNS and Zabbix already have their IPv6 addresses and default
routes (`<LAN>::1`): they wait for the routers. The IPv6 sessions of isp and
isp2 to you are already configured and waiting.

1. Give every router interface its IPv6 address from the table above (LANs
   `::1`, DMZ 2001:db8:1:80::1/64, uplinks 2001:db8:ffff:100::2/64 and
   2001:db8:2:100::2/64, loopbacks 2001:db8:1:ffff::1, ::2, ::3 /128).
2. OSPFv3: `router ospf6` with the same router-ids, `ipv6 ospf6 area 0` on
   the interfaces, LANs and DMZ passive, default originated by HQ.
3. BGP IPv6 on HQ: neighbor 2001:db8:ffff:100::1 (remote-as 65000) in
   the IPv6 address family; announce 2001:db8:1::/48.
4. Verify: `show ipv6 ospf6 neighbor`, `show ipv6 route`, looking glass
   (2001:db8:1::/48 accepted), `traceroute -6` from pc-wh1 to
   2001:db8:1:1::10 uses the p2p link, Gatus "www IPv6" turns green.
5. HQ's firewall already has IPv6 rules: read them in `nft list ruleset`.
   Why does IPv6 need a firewall but no NAT?
6. Lab 4 again for IPv6: iBGP over the IPv6 loopbacks, eBGP Factory -
   isp2, the same primary/backup policy. Check it with traceroute -6 from a
   Factory PC and from the isp2 looking glass.
7. Go live: `./ipv6-live.sh on` (in the lab directory). dns.corp starts
   answering AAAA records and the Zabbix IPv6 checks are enabled. Watch the
   traffic move to IPv6 by itself (interface graphs, or "Share of requests
   over IPv6" on erp/mes/wms in Zabbix). Question: why must AAAA records be
   published **last**, only after IPv6 routing works?

## The business at work (background traffic)

The order flow from the story runs all the time, as real HTTP between the
systems: erp (HQ), mes (Factory), wms (Warehouse), www (DMZ), and on the
internet the carrier (carrier.example.net), the supplier
(supplier.example.net), both in the cloud, and **customers** on isp2's broadband. Time is
compressed: a production batch takes about a minute, a "working day" 10 min.

| Flow | Path in the start state |
|------|-------------------------|
| erp releases orders to wms, wms reports shipments and stock | HQ <-> Warehouse, via Factory until Lab 1 |
| erp production orders -> mes, completions back | HQ <-> Factory |
| mes trucks finished products to wms | Factory <-> Warehouse |
| erp pulls web orders from www | HQ -> DMZ |
| customers order on www | internet -> DMZ |
| mes buys components, wms books the carrier | inside -> internet (PAT) |

Each system shows its numbers at `http://<system>/metrics` (JSON), and Zabbix
graphs them.

On top of that, the people: sales and office PCs, factory and warehouse
staff screens, and some big file transfers (`services/traffic/traffic.sh`).
Intensity for all of them is in `services/traffic/mode` on the lab host
(`off`, `low`, `normal`, `heavy`). What the "users" experienced, one line per
minute: `docker exec clab-course-pc-wh1 tail -f /var/log/traffic.log`.

Question: why does erp *pull* web orders from www, instead of www pushing
them to erp? (Look at the firewall's zone table.)

## Monitoring (pre-configured, nothing to set up)

Every deploy (web UI or CLI) configures Zabbix automatically: the `zbx-setup`
node runs `zabbix/provision.py` against the Zabbix API (allow a minute or two
after a fresh deploy; `docker logs clab-course-zbx-setup`). Open http://localhost:8080 (Admin / zabbix), group
**Course Lab**:

- **Routers** hq, factory, warehouse: SNMP over the management network
  (out-of-band). Interface traffic, errors, up/down, CPU, memory. (The provider
  routers are not yours to monitor; see the looking glass and Gatus.)
- **Services** erp, mes, wms, www, www-v6, web-shop (carrier), web-api
  (supplier): ping + HTTP check every 30 s, with a "web service is DOWN" trigger.
- **Business** on erp, mes, wms, www (Latest data, "biz."): orders by stage,
  backorders, oldest unshipped order, production, stock per model, whether
  each system can reach the systems it talks to and how much it has queued,
  share of IPv6. Triggers in business words: "Factory cannot deliver to the
  Warehouse", "Web orders not imported from www for 5 min", "Customer orders
  waiting for stock over 5 min", "Orders not shipped within a working day".
- The `-v6` hosts are **disabled** until Lab 5 (`./ipv6-live.sh on` enables them).
- **DNS** dns: resolves erp.corp every 30 s (external check `zabbix/dnscheck.sh`),
  trigger "Internal DNS ... does not resolve erp.corp".
- **Internet uplink** internet-uplink: every 15 s a traceroute from the NOC
  probe to the transit backbone (198.18.100.1) shows which provider carries
  the company's internet traffic (external check `zabbix/uplink.sh`).
  Problem "Running on the backup ISP" (Lab 4).
- **Sites** site-hq/factory/warehouse and their `-v6` twins: ping to a PC on
  each LAN over IPv4 and IPv6.
- **Zabbix server** (group "Zabbix servers"): Zabbix watching itself - queue,
  pollers, caches. Worth a look when many checks fail at once.

The Zabbix server also sits on the HQ LAN (10.1.1.50, 2001:db8:1:1::50) and runs the service and
site checks *through the routed network*, like a NOC probe, while SNMP to
the routers goes over the management network. Compare the two when routing
breaks.

Exercises (failure exercises: Lab 2):
1. Find the unused HQ-Warehouse link from the interface graphs alone.
2. Shut HQ eth3 (to the ISP). Compare Gatus (outside view, http://localhost:8082)
   with Zabbix (inside view). Who notices what, and who would call whom?
3. Pretend www was hacked: `docker exec -it clab-course-www sh`. Try
   `nslookup erp.corp`, then `wget -T3 -O- http://erp.corp/`. Which works, and
   which `counter drop` on HQ went up? What else could the attacker still do?

## Reset

Redeploy from the web UI, or from the lab directory:

```
./start-lab.sh               # full rebuild, waits until Zabbix is provisioned
./apply-config.sh start      # reset the three routers to the start state
```

## Shut down and clean up

In the web UI: **Destroy** on the lab. From the lab directory:

```
sudo containerlab destroy -t course.clab.yml         # stop: remove the lab's containers and links
sudo containerlab destroy -t course.clab.yml --cleanup  # also delete the lab directory (clab-course/)
```

All lab state lives in the containers, so the next deploy starts fresh
either way. If a failed deploy left containers behind:

```
sudo docker rm -f $(sudo docker ps -aq --filter label=containerlab=course)
```

To also free the disk space of the lab's images (about 2 GB; other labs may
share some of them):

```
sudo docker image rm quay.io/frrouting/frr:10.2.1 nicolaka/netshoot \
  python:3.12-alpine postgres:16-alpine ghcr.io/twin/gatus:latest \
  zabbix/zabbix-server-pgsql:alpine-7.0-latest \
  zabbix/zabbix-web-nginx-pgsql:alpine-7.0-latest
```

The host tools from `setup-host.sh` stay installed. To stop link capture
(Edgeshark): `sudo docker compose -p edgeshark down`.
