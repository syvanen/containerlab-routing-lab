#!/usr/bin/env python3
"""Tiny authoritative DNS server for the lab's internal zone (stdlib only).

Answers A and AAAA queries from /services/dns/hosts (format: "<ip> <name>
[name...]", IPv4 or IPv6). Unknown names get NXDOMAIN, other types NODATA
(NOTIMP for non-query opcodes). UDP port 53 on IPv4 and IPv6.
Reloads the hosts file when it changes.

AAAA records are only served while the flag file DNS_V6_FLAG (/run/ipv6-live)
exists; scripts/ipv6-live.sh on|off sets it.
"""
import ipaddress
import os
import select
import socket
import struct
import sys
import time

HOSTS = os.environ.get("DNS_HOSTS", "/services/dns/hosts")
V6_FLAG = os.environ.get("DNS_V6_FLAG", "/run/ipv6-live")
TTL = 30
_records, _mtime = {}, 0.0


def load():
    global _records, _mtime
    try:
        m = os.path.getmtime(HOSTS)
    except OSError:
        return
    if m == _mtime:
        return
    recs = {}
    for line in open(HOSTS):
        line = line.split("#", 1)[0].split()
        if len(line) >= 2:
            for name in line[1:]:
                recs.setdefault(name.lower().rstrip("."), []).append(line[0])
    _records, _mtime = recs, m
    print(f"loaded {len(recs)} names from {HOSTS}", flush=True)


def parse_name(data, off):
    labels = []
    while True:
        n = data[off]
        if n == 0:
            return ".".join(labels), off + 1
        if n & 0xC0:  # compression pointer (not expected in queries)
            ptr = struct.unpack("!H", data[off:off + 2])[0] & 0x3FFF
            name, _ = parse_name(data, ptr)
            labels.append(name)
            return ".".join(labels), off + 2
        labels.append(data[off + 1:off + 1 + n].decode(errors="replace"))
        off += 1 + n


def answer(q):
    tid, flags, qd = struct.unpack("!HHH", q[:6])
    opcode = (flags >> 11) & 0xF
    rd = flags & 0x0100
    if opcode != 0 or qd != 1:
        return struct.pack("!HHHHHH", tid, 0x8000 | rd | 4, 0, 0, 0, 0)  # NOTIMP
    name, off = parse_name(q, 12)
    qtype, qclass = struct.unpack("!HH", q[off:off + 4])
    question = q[12:off + 4]
    ips = _records.get(name.lower().rstrip("."), [])
    if not ips:
        return struct.pack("!HHHHHH", tid, 0x8400 | rd | 3, 1, 0, 0, 0) + question  # NXDOMAIN
    answers = b""
    count = 0
    v6_live = os.path.exists(V6_FLAG)
    for ip in ips if qclass == 1 else []:
        addr = ipaddress.ip_address(ip)
        if addr.version == 4 and qtype in (1, 255):  # A or ANY
            answers += struct.pack("!HHHIH", 0xC00C, 1, 1, TTL, 4) + addr.packed
            count += 1
        elif addr.version == 6 and qtype in (28, 255) and v6_live:  # AAAA or ANY
            answers += struct.pack("!HHHIH", 0xC00C, 28, 1, TTL, 16) + addr.packed
            count += 1
    # authoritative answer, no error (empty answer = NODATA for other types)
    return struct.pack("!HHHHHH", tid, 0x8400 | rd, 1, count, 0, 0) + question + answers


def main():
    load()
    port = int(os.environ.get("DNS_PORT", "53"))
    socks = []
    s4 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s4.bind(("0.0.0.0", port))
    socks.append(s4)
    try:
        s6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        s6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        s6.bind(("::", port))
        socks.append(s6)
    except OSError as e:
        print(f"no IPv6 listener: {e}", file=sys.stderr, flush=True)
    print(f"dns listening on udp/{port} ({len(socks)} sockets)", flush=True)
    last = 0.0
    while True:
        ready, _, _ = select.select(socks, [], [])
        s = ready[0]
        data, addr = s.recvfrom(512)
        if time.time() - last > 2:
            load()
            last = time.time()
        try:
            s.sendto(answer(data), addr)
        except Exception as e:  # noqa: BLE001 - never die on a bad packet
            print(f"bad query from {addr}: {e}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
