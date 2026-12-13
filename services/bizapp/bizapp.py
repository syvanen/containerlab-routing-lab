#!/usr/bin/env python3
"""The company's business applications for the lab (stdlib only).

One file, role by argv: erp | www | mes | wms | supplier | carrier

Story: products are built to stock at the Factory (mes), distributed from the
Warehouse (wms). Orders come from HQ sales (erp) and the web shop (www, DMZ).
erp checks stock and releases orders to wms, or keeps them as backorders and
plans production; mes builds batches, buys components from the supplier and
trucks finished products to wms; wms ships with the carrier and reports to erp.

Calls to other systems go through an outbound queue. GET /metrics (inside sources only on www) gives the
numbers Zabbix graphs.

Each role also serves static files from WWW_ROOT (index page, bulk files).
Env: see CONFIG below. Time is compressed: a "working day" is DAY seconds.
"""
import ipaddress
import json
import os
import random
import re
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

E = os.environ.get
CONFIG = {
    "bind": E("BIZ_BIND", "::"),
    "port": int(E("BIZ_PORT", "80")),
    "root": E("WWW_ROOT", "/var/www"),
    "erp": E("ERP_URL", "http://erp.corp"),
    "www": E("WWW_URL", "http://www.corp"),
    "wms": E("WMS_URL", "http://wms.corp"),
    "supplier": E("SUPPLIER_URL", "http://supplier.example.net"),
    "carrier": E("CARRIER_URL", "http://carrier.example.net"),
    "tick": float(E("TICK", "2")),            # worker loop period (s)
    "produce": (float(E("PRODUCE_MIN", "20")), float(E("PRODUCE_MAX", "60"))),
    "ship": (float(E("SHIP_MIN", "10")), float(E("SHIP_MAX", "30"))),
    "lines": int(E("MES_LINES", "3")),        # production lines at the Factory
    "day": float(E("DAY", "600")),            # one compressed working day (s)
    # who may read internal endpoints on www (pending orders, metrics)
    "inside": [ipaddress.ip_network(n) for n in E("INSIDE_NETS", "10.0.0.0/8,2001:db8:1::/48").split(",")],
}
MODELS = {  # model: (reorder point, batch size, initial warehouse stock)
    "Product-A": (20, 20, 30),
    "Product-B": (10, 10, 15),
    "Product-C": (5, 5, 6),
}
LINES = ["assembly", "electronics", "final test"]
MAX_BODY = 4096          # largest request body we accept
MAX_RESP = 256 * 1024    # largest reply we read from another system
MAX_IMPORT = 200         # web orders erp takes from www per poll
NAME_RE = re.compile(r"[A-Za-z0-9 .,&'-]{1,64}")
TIMEOUT = 3

LOCK = threading.RLock()
START = time.time()


def now():
    return time.time()


def log(msg):
    print(f"{time.strftime('%H:%M:%S')} {ROLE} {msg}", flush=True)


# ---------------------------------------------------------------- outbound --

class Outbound:
    """Calls to other systems: queued, retried, tracked per peer."""

    def __init__(self):
        self.queue = []      # dicts: peer, path, body, since, key
        self.peers = {}      # peer -> {"ok": 0/1, "last_ok": ts, "errors": n, "calls": n}

    def peer(self, name):
        return self.peers.setdefault(name, {"ok": 1, "last_ok": now(), "errors": 0, "calls": 0})

    def call(self, peer, method, path, body=None):
        """One HTTP call; returns parsed JSON or raises."""
        p = self.peer(peer)
        p["calls"] += 1
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(CONFIG[peer] + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read(MAX_RESP + 1)
                if len(raw) > MAX_RESP:
                    raise ValueError(f"reply from {peer} larger than {MAX_RESP} bytes")
                out = json.loads(raw or b"null")
        except Exception:
            p["ok"], p["errors"] = 0, p["errors"] + 1
            raise
        p["ok"], p["last_ok"] = 1, now()
        return out

    def send(self, peer, path, body, key=None):
        """Queue a POST; with key, a newer message replaces a queued one."""
        with LOCK:
            if key:
                self.queue = [m for m in self.queue if m.get("key") != key]
            self.queue.append({"peer": peer, "path": path, "body": body, "since": now(), "key": key})

    def flush(self):
        with LOCK:
            todo = list(self.queue)
        failed_peers = set()
        for m in todo:
            if m["peer"] in failed_peers:
                continue  # keep order per peer, don't hammer a dead one
            try:
                self.call(m["peer"], "POST", m["path"], m["body"])
            except Exception:  # noqa: BLE001
                failed_peers.add(m["peer"])
                continue
            with LOCK:
                if m in self.queue:
                    self.queue.remove(m)

    def metrics(self):
        with LOCK:
            out = {}
            for name, p in self.peers.items():
                q = [m for m in self.queue if m["peer"] == name]
                out[name] = {"ok": p["ok"], "last_ok_age": round(now() - p["last_ok"]),
                             "errors": p["errors"], "calls": p["calls"], "queued": len(q),
                             "oldest_queued_age": round(now() - min((m["since"] for m in q), default=now()))}
            return out


OUT = Outbound()


# ------------------------------------------------------------------ roles --

def age(ts_list):
    return round(now() - min(ts_list, default=now()))


class Erp:
    def __init__(self):
        self.orders = {}         # id -> order
        self.next_id = 1000
        self.stock = {m: 0 for m in MODELS}   # mirror of wms on-hand stock (from sync)
        self.synced = False      # no planning before the first stock report
        self.prod = {}           # production order id -> po
        self.next_po = 1
        self.web_imported = 0

    def new_order(self, channel, customer, model, qty):
        with LOCK:
            oid = self.next_id
            self.next_id += 1
            self.orders[oid] = {"id": oid, "channel": channel, "customer": customer, "model": model,
                                "qty": qty, "status": "new", "created": now(), "released": None}
            return oid

    def reserved(self, model):
        return sum(o["qty"] for o in self.orders.values() if o["model"] == model and o["status"] == "released")

    def tick(self):
        # 1. import web orders from www
        try:
            pending = OUT.call("www", "GET", "/api/orders/pending")
            refs = []
            if not isinstance(pending, list):
                raise ValueError("www: pending orders is not a list")
            for w in pending[:MAX_IMPORT]:
                try:  # validate each order
                    self.new_order("web", *valid_order(w))
                except (ValueError, TypeError):
                    pass
                refs.append(w.get("ref") if isinstance(w, dict) else None)
            if refs:
                OUT.call("www", "POST", "/api/orders/ack", {"refs": refs})
                self.web_imported += len(refs)
        except Exception:  # noqa: BLE001 - counted in OUT.peers
            pass
        with LOCK:
            # 2. stock check: release in order of arrival while stock allows
            for o in sorted(self.orders.values(), key=lambda o: o["id"]):
                if o["status"] in ("new", "backorder"):
                    free = self.stock[o["model"]] - self.reserved(o["model"])
                    if free >= o["qty"]:
                        o["status"], o["released"] = "released", now()
                        OUT.send("wms", "/api/pick", {"order_id": o["id"], "model": o["model"], "qty": o["qty"]})
                    elif o["status"] == "new":
                        o["status"] = "backorder"
            # 3. production planning: keep projected stock above the reorder point
            for m, (rop, batch, _) in MODELS.items() if self.synced else ():
                coming = sum(p["qty"] for p in self.prod.values() if p["model"] == m and p["status"] != "completed")
                waiting = sum(o["qty"] for o in self.orders.values() if o["model"] == m and o["status"] == "backorder")
                if self.stock[m] - self.reserved(m) + coming - waiting < rop:
                    self.prod[self.next_po] = {"id": self.next_po, "model": m, "qty": batch,
                                               "status": "planned", "created": now()}
                    self.next_po += 1
            # forget old finished orders (keep memory flat)
            cut = now() - 3 * CONFIG["day"]
            for oid in [k for k, o in self.orders.items() if o["status"] == "shipped" and o["shipped"] < cut]:
                del self.orders[oid]
            for pid in [k for k, p in self.prod.items() if p["status"] == "completed" and p["done"] < cut]:
                del self.prod[pid]

    def api(self, method, path, body, client):
        if method == "POST" and path == "/api/orders":
            customer, model, qty = valid_order(body)
            oid = self.new_order("sales", customer, model, qty)
            return 201, {"id": oid}
        m = re.fullmatch(r"/api/orders/(\d+)", path)
        if method == "GET" and m:
            o = self.orders.get(int(m.group(1)))
            return (200, public_order(o)) if o else (404, {"error": "no such order"})
        if method == "GET" and path == "/api/orders":
            with LOCK:
                return 200, counts(self.orders.values(), "status")
        if method == "GET" and path == "/api/stock":
            return 200, self.stock
        if method == "POST" and path == "/api/stock":
            if not isinstance(body, dict) or set(body) - set(MODELS) or not all(
                    isinstance(v, int) and 0 <= v < 10**6 for v in body.values()):
                return 400, {"error": "bad stock"}
            with LOCK:
                self.stock.update(body)
                self.synced = True
            return 200, {"ok": True}
        if method == "GET" and path == "/api/production-orders":
            with LOCK:
                return 200, [p for p in self.prod.values() if p["status"] == "planned"][:10]
        m = re.fullmatch(r"/api/production-orders/(\d+)", path)
        if method == "POST" and m:
            p = self.prod.get(int(m.group(1)))
            status = body.get("status") if isinstance(body, dict) else None
            if not p or status not in ("started", "completed"):
                return 400, {"error": "bad production order update"}
            with LOCK:
                if p["status"] == "planned" or status == "completed":
                    p["status"] = status
                    if status == "completed":
                        p["done"] = now()
            return 200, {"ok": True}
        if method == "POST" and path == "/api/shipments":
            oid = body.get("order_id") if isinstance(body, dict) else None
            with LOCK:
                o = self.orders.get(oid) if isinstance(oid, int) else None
                if not o:
                    return 400, {"error": "unknown order"}
                if o["status"] != "shipped":
                    o["status"], o["shipped"] = "shipped", now()
                    o["tracking"] = str(body.get("tracking", ""))[:32]
            return 200, {"ok": True}
        return None

    def metrics(self):
        with LOCK:
            os_ = list(self.orders.values())
            return {
                "orders": counts(os_, "status", ["new", "backorder", "released", "shipped"]),
                "orders_by_channel": counts(os_, "channel", ["sales", "web"]),
                "oldest_backorder_age": age([o["created"] for o in os_ if o["status"] == "backorder"]),
                "oldest_unshipped_age": age([o["created"] for o in os_ if o["status"] in ("new", "backorder", "released")]),
                "oldest_released_age": age([o["released"] for o in os_ if o["status"] == "released"]),
                "production_orders": counts(self.prod.values(), "status", ["planned", "started", "completed"]),
                "stock": dict(self.stock),
                "web_imported": self.web_imported,
            }


class Www:
    def __init__(self):
        self.pending = {}   # ref -> web order
        self.next_ref = 1
        self.accepted = 0

    def api(self, method, path, body, client):
        if method == "POST" and path == "/api/orders":
            customer, model, qty = valid_order(body)
            with LOCK:
                if len(self.pending) >= 5000:
                    return 503, {"error": "order intake full, try later"}
                ref = f"W{self.next_ref}"
                self.next_ref += 1
                self.pending[ref] = {"ref": ref, "customer": customer, "model": model, "qty": qty, "since": now()}
                self.accepted += 1
            return 202, {"ref": ref, "status": "received"}
        if path.startswith("/api/orders/") and not inside(client):
            return 403, {"error": "internal"}
        if method == "GET" and path == "/api/orders/pending":
            with LOCK:
                return 200, [{k: v for k, v in w.items() if k != "since"} for w in list(self.pending.values())[:200]]
        if method == "POST" and path == "/api/orders/ack":
            refs = body.get("refs") if isinstance(body, dict) else None
            if not isinstance(refs, list):
                return 400, {"error": "refs list expected"}
            with LOCK:
                for r in refs:
                    self.pending.pop(r, None) if isinstance(r, str) else None
            return 200, {"ok": True}
        if method == "GET" and path == "/api/catalog":
            return 200, sorted(MODELS)
        return None

    def tick(self):
        pass

    def metrics(self):
        with LOCK:
            return {"pending": len(self.pending), "accepted": self.accepted,
                    "oldest_pending_age": age([w["since"] for w in self.pending.values()])}


class Mes:
    def __init__(self):
        self.wip = {}        # po id -> {model, qty, line, started, ready}
        self.completed = 0
        self.units = 0

    def tick(self):
        with LOCK:
            busy = {w["line"] for w in self.wip.values()}
            free = [ln for ln in LINES[:CONFIG["lines"]] if ln not in busy]
        if free:
            try:
                planned = OUT.call("erp", "GET", "/api/production-orders") or []
            except Exception:  # noqa: BLE001
                planned = []
            for po in planned:
                if not free or po["id"] in self.wip:
                    continue
                try:
                    OUT.call("erp", "POST", f"/api/production-orders/{po['id']}", {"status": "started"})
                except Exception:  # noqa: BLE001
                    break
                line = free.pop(0)
                with LOCK:
                    self.wip[po["id"]] = {"model": po["model"], "qty": po["qty"], "line": line,
                                          "started": now(), "ready": now() + random.uniform(*CONFIG["produce"])}
                # components for the batch
                OUT.send("supplier", "/api/purchase-orders",
                         {"for_batch": po["id"], "items": {"motor": 4 * po["qty"], "battery": po["qty"],
                                                           "camera": po["qty"]}})
        with LOCK:
            for pid, w in list(self.wip.items()):
                if now() >= w["ready"]:
                    del self.wip[pid]
                    self.completed += 1
                    self.units += w["qty"]
                    # truckload to the warehouse, completion to erp
                    OUT.send("wms", "/api/receive", {"po_id": pid, "model": w["model"], "qty": w["qty"]})
                    OUT.send("erp", f"/api/production-orders/{pid}", {"status": "completed"})

    def api(self, method, path, body, client):
        if method == "GET" and path == "/api/production":
            with LOCK:
                return 200, {"lines": {ln: next(({"batch": pid, "model": w["model"], "qty": w["qty"],
                                                  "done_in": max(0, round(w["ready"] - now()))}
                                                 for pid, w in self.wip.items() if w["line"] == ln), "idle")
                                       for ln in LINES[:CONFIG["lines"]]},
                             "units_today": self.units}
        if method == "GET" and path == "/api/machines":
            return 200, {"machines": [{"line": ln, "state": "ok"} for ln in LINES[:CONFIG["lines"]]]}
        return None

    def metrics(self):
        with LOCK:
            return {"wip": len(self.wip), "batches_completed": self.completed, "units": self.units}


class Wms:
    def __init__(self):
        self.stock = {m: s for m, (_, _, s) in MODELS.items()}
        self.received = set()    # po ids (idempotent receive)
        self.picks = {}          # order id -> pick
        self.shipped = 0
        self.last_sync = 0

    def api(self, method, path, body, client):
        if method == "POST" and path == "/api/receive":
            if not isinstance(body, dict) or not isinstance(body.get("po_id"), int) \
                    or body.get("model") not in MODELS or not valid_qty(body.get("qty"), 1000):
                return 400, {"error": "bad goods receipt"}
            with LOCK:
                if body["po_id"] not in self.received:
                    self.received.add(body["po_id"])
                    self.stock[body["model"]] += body["qty"]
            return 200, {"ok": True}
        if method == "POST" and path == "/api/pick":
            if not isinstance(body, dict) or not isinstance(body.get("order_id"), int) \
                    or body.get("model") not in MODELS or not valid_qty(body.get("qty"), 50):
                return 400, {"error": "bad pick request"}
            with LOCK:
                self.picks.setdefault(body["order_id"], {"model": body["model"], "qty": body["qty"],
                                                         "since": now(), "ready": None})
            return 200, {"ok": True}
        if method == "GET" and path in ("/api/inventory", "/api/stock"):
            with LOCK:
                return 200, {"stock": dict(self.stock), "picks_waiting": len(self.picks)}
        return None

    def tick(self):
        with LOCK:
            for oid, p in list(self.picks.items()):
                if p["ready"] is None and self.stock[p["model"]] >= p["qty"]:
                    self.stock[p["model"]] -= p["qty"]          # picked and packed
                    p["ready"] = now() + random.uniform(*CONFIG["ship"])
                elif p["ready"] and now() >= p["ready"]:
                    del self.picks[oid]
                    self.shipped += 1
                    tracking = f"HD{oid}"
                    OUT.send("carrier", "/api/shipments", {"tracking": tracking, "parcels": p["qty"]})
                    OUT.send("erp", "/api/shipments", {"order_id": oid, "tracking": tracking})
            if now() - self.last_sync >= 10:
                self.last_sync = now()
                # on hand = shelf stock + packed parcels not yet shipped
                onhand = dict(self.stock)
                for p in self.picks.values():
                    if p["ready"]:
                        onhand[p["model"]] += p["qty"]
                OUT.send("erp", "/api/stock", onhand, key="stock-sync")

    def metrics(self):
        with LOCK:
            return {"stock": dict(self.stock), "picks_waiting": len(self.picks),
                    "oldest_pick_age": age([p["since"] for p in self.picks.values()]),
                    "shipped": self.shipped, "trucks_received": len(self.received)}


class Partner:
    """supplier / carrier on the internet: accept and count, nothing more."""

    def __init__(self, path):
        self.path, self.count = path, 0

    def api(self, method, path, body, client):
        if method == "POST" and path == self.path:
            if not isinstance(body, dict):
                return 400, {"error": "json object expected"}
            with LOCK:
                self.count += 1
            return 201, {"ok": True, "n": self.count}
        if method == "GET" and path.startswith("/api/track/"):
            return 200, {"status": random.choice(["in transit", "out for delivery", "delivered"])}
        return None

    def tick(self):
        pass

    def metrics(self):
        return {"received": self.count}


# ---------------------------------------------------------------- helpers --

def valid_qty(q, top):
    return isinstance(q, int) and not isinstance(q, bool) and 1 <= q <= top


def valid_order(body):
    if not isinstance(body, dict):
        raise ValueError("json object expected")
    customer, model, qty = body.get("customer"), body.get("model"), body.get("qty")
    if not isinstance(customer, str) or not NAME_RE.fullmatch(customer):
        raise ValueError("customer: 1-64 letters, digits, space .,&'-")
    if model not in MODELS:
        raise ValueError(f"model: one of {sorted(MODELS)}")
    if not valid_qty(qty, 50):
        raise ValueError("qty: integer 1-50")
    return customer, model, qty


def public_order(o):
    return {k: o[k] for k in ("id", "model", "qty", "status") if k in o} | (
        {"tracking": o["tracking"]} if o.get("tracking") else {})


def counts(items, field, keys=()):
    out = dict.fromkeys(keys, 0)
    for i in items:
        out[i[field]] = out.get(i[field], 0) + 1
    return out


def inside(client):
    try:
        a = ipaddress.ip_address(client)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return any(a in n for n in CONFIG["inside"])


# ------------------------------------------------------------------- http --

STATS = {"requests": 0, "ipv4": 0, "ipv6": 0, "errors": 0, "time_total": 0.0}


class Handler(BaseHTTPRequestHandler):
    server_version = "Biz/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet; minute summaries instead
        pass

    def client(self):
        c = self.client_address[0]
        return c[7:] if c.startswith("::ffff:") else c

    def reply(self, code, obj=None, ctype="application/json", raw=None):
        data = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def handle_one(self, method):
        t0 = time.monotonic()
        c = self.client()
        path = self.path.split("?", 1)[0]
        try:
            if method == "POST":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                if n < 0:
                    self.close_connection = True
                    return self.reply(400, {"error": "bad Content-Length"})
                if n > MAX_BODY:
                    self.close_connection = True  # unread body left on the socket
                    return self.reply(413, {"error": "body too large"})
                try:
                    body = json.loads(self.rfile.read(n) or b"null")
                except ValueError:
                    return self.reply(400, {"error": "invalid json"})
            else:
                body = None
            if path == "/metrics" and method == "GET":
                if ROLE == "www" and not inside(c):
                    return self.reply(403, {"error": "internal"})
                return self.reply(200, metrics())
            if path.startswith("/api/"):
                try:
                    r = APP.api(method, path, body, c)
                except ValueError as e:
                    r = (400, {"error": str(e)})
                if r is None:
                    return self.reply(404, {"error": "not found"})
                if r[0] >= 400:
                    STATS["errors"] += 1
                return self.reply(*r)
            if method in ("GET", "HEAD"):
                return self.static(path)
            return self.reply(405, {"error": "method not allowed"})
        finally:
            with LOCK:
                STATS["requests"] += 1
                STATS["ipv6" if ":" in c else "ipv4"] += 1
                STATS["time_total"] += time.monotonic() - t0

    def static(self, path):
        root = os.path.realpath(CONFIG["root"])
        f = os.path.realpath(os.path.join(root, path.lstrip("/")))
        if os.path.isdir(f):
            f = os.path.join(f, "index.html")
        if not (f == root or f.startswith(root + os.sep)) or not os.path.isfile(f):
            return self.reply(404, {"error": "not found"})
        ctype = "text/html" if f.endswith(".html") else "application/json" if f.endswith(".json") \
            else "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(os.path.getsize(f)))
        self.end_headers()
        if self.command != "HEAD":
            with open(f, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile)

    def do_GET(self):
        self.handle_one("GET")

    def do_HEAD(self):
        self.handle_one("GET")

    def do_POST(self):
        self.handle_one("POST")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    address_family = socket.AF_INET6 if ":" in CONFIG["bind"] else socket.AF_INET

    def server_bind(self):
        if self.address_family == socket.AF_INET6:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)  # v4 + v6
        super().server_bind()


def metrics():
    with LOCK:
        s = dict(STATS)
    total = s["requests"] or 1
    return {"role": ROLE, "uptime": round(now() - START), "app": APP.metrics(), "peers": OUT.metrics(),
            "http": {"requests": s["requests"], "ipv4": s["ipv4"], "ipv6": s["ipv6"], "errors": s["errors"],
                     "ipv6_share": round(s["ipv6"] / total, 3),
                     "avg_ms": round(1000 * s["time_total"] / total, 1)}}


def worker():
    last = now()
    while True:
        try:
            APP.tick()
            OUT.flush()
        except Exception as e:  # noqa: BLE001 - the app must keep running
            log(f"worker error: {e!r}")
        if now() - last >= 60:
            last = now()
            m = metrics()
            log(f"app={json.dumps(m['app'], separators=(',', ':'))} "
                f"queued={ {k: v['queued'] for k, v in m['peers'].items()} } http={m['http']['requests']}")
        time.sleep(CONFIG["tick"])


ROLES = {"erp": Erp, "www": Www, "mes": Mes, "wms": Wms,
         "supplier": lambda: Partner("/api/purchase-orders"), "carrier": lambda: Partner("/api/shipments")}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ROLES:
        sys.exit(f"usage: bizapp.py {'|'.join(ROLES)}")
    ROLE = sys.argv[1]
    APP = ROLES[ROLE]()
    threading.Thread(target=worker, daemon=True).start()
    log(f"listening on [{CONFIG['bind']}]:{CONFIG['port']}")
    Server((CONFIG["bind"], CONFIG["port"]), Handler).serve_forever()
