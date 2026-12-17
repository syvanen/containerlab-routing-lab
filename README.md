# Routing lab: from static to OSPF + BGP

A [containerlab](https://containerlab.dev) lab for learning routing step by
step: a company network that runs on static routes is moved to OSPF, eBGP to
an ISP, a second ISP with primary/backup and IPv6, with a small multi-AS
internet, Zabbix monitoring, a looking glass and real application traffic.
All routers are FRR. Reference solutions are not part of this repository.

![Lab topology](images/topology.svg)

The labs themselves are in **[LABS.md](LABS.md)**, the student handbook.

## Contents

- [Running it](#running-it)
- [Web pages](#web-pages)
- [Reset](#reset)
- [Shut down and clean up](#shut-down-and-clean-up)
- [Repository layout](#repository-layout)
- [License](#license)
- [Lab handbook (LABS.md)](LABS.md)

## Running it

Needs a Linux host: a fresh Ubuntu 26.04 LTS or Debian 13, amd64 or arm64
(the lab runs on an Ubuntu 26.04 arm64 VM, 8 vCPU, 4 GB RAM; every image is
multi-arch). From a clone of this repository:

```
sudo scripts/setup-host.sh   # Docker, containerlab, API server, web UI, Edgeshark
                             # (official installers, pinned versions; safe to re-run)
# log out and back in (new groups), then:
scripts/start-lab.sh         # deploys routing-lab.clab.yml and waits until Zabbix is ready
```

`setup-host.sh` adds you to the `docker`, `clab_admins` and `clab_api`
groups; the web UI signs in with your Linux user and password. Link capture
opens Wireshark in the browser; the script's last lines show how to use
Wireshark on a Mac instead.

Or from the containerlab web UI, without a clone: import this repository
from GitHub (`https://github.com/syvanen/routing-lab`) as a
new lab, then deploy it there. The import clones into a folder named after
the repository, `routing-lab`, which matches the lab name in the topology;
the web UI relies on that (link capture). If you clone it yourself, keep the
folder name `routing-lab`. `routing-lab.clab.md` is the lab guide in the UI's Guide tab.

## Web pages

Replace `<host>` with the lab host's address (`localhost` on the host itself).

| What | URL | Notes |
|------|-----|-------|
| containerlab web UI | https://\<host\>:3001 | topology, terminals, lab guide, link capture; log in with your Linux user (self-signed certificate) |
| Zabbix (NOC monitoring) | http://\<host\>:8080 | Admin / zabbix |
| Looking glass (ISP routers) | http://\<host\>:8081 | read-only BGP view of isp, isp2, transit |
| Uptime monitor (Gatus) | http://\<host\>:8082 | the outside view from the cloud |
| Edgeshark | http://\<host\>:5001 | packet capture backend used by the web UI |

## Reset

Redeploy from the web UI, or from the lab directory:

```
scripts/start-lab.sh               # full rebuild, waits until Zabbix is provisioned
scripts/apply-config.sh start      # reset the three routers to the start state
```

## Shut down and clean up

In the web UI: **Destroy** on the lab. From the lab directory:

```
sudo containerlab destroy -t routing-lab.clab.yml         # stop: remove the lab's containers and links
sudo containerlab destroy -t routing-lab.clab.yml --cleanup  # also delete the lab directory (clab-routing-lab/)
```

All lab state lives in the containers, so the next deploy starts fresh
either way. If a failed deploy left containers behind:

```
sudo docker rm -f $(sudo docker ps -aq --filter label=containerlab=routing-lab)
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
## Repository layout

| Path | What |
|------|------|
| `LABS.md` | student handbook: the network, the tools, Labs 1-5 |
| `routing-lab.clab.yml` | the containerlab topology (lab name `routing-lab`) |
| `routing-lab.clab.yml.annotations.json` | web UI layout of the topology |
| `routing-lab.clab.md` | lab guide shown in the web UI's Guide tab |
| `configs/` | router start configs, provider (internet) configs, edge firewall |
| `services/` | site servers, business apps, DNS, traffic, Zabbix provisioning, looking glass, uptime monitor, self-check |
| `scripts/` | host setup, deploy, router reset, IPv6 switch |
| `images/` | topology diagram (SVG export from the web UI) |
| `tests/` | unit tests (`python3 -m unittest discover tests`) |

## License

Code under MIT (`LICENSE`), text and docs under CC BY-SA 4.0
(`LICENSE-docs`).
