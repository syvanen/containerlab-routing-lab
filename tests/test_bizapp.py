"""End-to-end tests for services/bizapp/bizapp.py: all roles on localhost.

Run: python3 -m unittest discover tests
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

APP = os.path.join(os.path.dirname(__file__), "..", "services", "bizapp", "bizapp.py")
ROLES = ["erp", "www", "mes", "wms", "supplier", "carrier"]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORTS = {r: free_port() for r in ROLES}
URL = {r: f"http://127.0.0.1:{p}" for r, p in PORTS.items()}
ENV = dict(os.environ, BIZ_BIND="127.0.0.1", TICK="0.2", PRODUCE_MIN="0.5", PRODUCE_MAX="1",
           SHIP_MIN="0.3", SHIP_MAX="0.6", INSIDE_NETS="127.0.0.0/8",
           ERP_URL=URL["erp"], WWW_URL=URL["www"], WMS_URL=URL["wms"],
           SUPPLIER_URL=URL["supplier"], CARRIER_URL=URL["carrier"])


def req(role, method, path, body=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    r = urllib.request.Request(URL[role] + path, data=data, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read() or b"null")


def wait(cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            v = cond()
            if v:
                return v
        except OSError:
            pass
        time.sleep(0.2)
    raise AssertionError("condition not met in time")


class BizApp(unittest.TestCase):
    procs = {}

    @classmethod
    def start(cls, role):
        env = dict(ENV, BIZ_PORT=str(PORTS[role]), WWW_ROOT=cls.root)
        cls.procs[role] = subprocess.Popen([sys.executable, "-I", APP, role], env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait(lambda: req(role, "GET", "/metrics")[0] == 200)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        with open(os.path.join(cls.root, "index.html"), "w") as f:
            f.write("<h1>test</h1>")
        for r in ROLES:
            cls.start(r)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs.values():
            p.kill()
            p.wait()
        cls.tmp.cleanup()

    def order_status(self, oid):
        return req("erp", "GET", f"/api/orders/{oid}")[1]["status"]

    def test_1_sales_order_ships(self):
        code, r = req("erp", "POST", "/api/orders", {"customer": "Agri Coop", "model": "Product-A", "qty": 2})
        self.assertEqual(code, 201)
        wait(lambda: self.order_status(r["id"]) == "shipped")
        self.assertGreater(req("carrier", "GET", "/metrics")[1]["app"]["received"], 0)

    def test_2_web_order_pulled_by_erp(self):
        code, r = req("www", "POST", "/api/orders", {"customer": "Jane Doe", "model": "Product-B", "qty": 1})
        self.assertEqual(code, 202)
        wait(lambda: req("erp", "GET", "/metrics")[1]["app"]["web_imported"] >= 1)
        wait(lambda: req("www", "GET", "/metrics")[1]["app"]["pending"] == 0)

    def test_3_backorder_needs_production(self):
        # more Product-C than the warehouse holds (6): backorder until the factory delivers
        code, r = req("erp", "POST", "/api/orders", {"customer": "Big Farm", "model": "Product-C", "qty": 12})
        self.assertEqual(code, 201)
        wait(lambda: self.order_status(r["id"]) == "backorder", 5)
        wait(lambda: self.order_status(r["id"]) == "shipped", 40)
        self.assertGreater(req("mes", "GET", "/metrics")[1]["app"]["batches_completed"], 0)
        self.assertGreater(req("supplier", "GET", "/metrics")[1]["app"]["received"], 0)

    def test_4_wms_down_backlog_then_drains(self):
        self.procs["wms"].kill()
        self.procs["wms"].wait()
        _, r = req("erp", "POST", "/api/orders", {"customer": "Shop A", "model": "Product-A", "qty": 1})
        wait(lambda: req("erp", "GET", "/metrics")[1]["peers"]["wms"]["ok"] == 0)
        wait(lambda: req("erp", "GET", "/metrics")[1]["peers"]["wms"]["queued"] >= 1)
        self.assertNotEqual(self.order_status(r["id"]), "shipped")
        self.start("wms")
        wait(lambda: self.order_status(r["id"]) == "shipped", 30)
        wait(lambda: req("erp", "GET", "/metrics")[1]["peers"]["wms"]["queued"] == 0)

    def test_5_bad_input(self):
        bad = [{"customer": "x", "model": "Product-X", "qty": 1},
               {"customer": "x", "model": "Product-A", "qty": 0},
               {"customer": "x", "model": "Product-A", "qty": True},
               {"customer": "<script>", "model": "Product-A", "qty": 1},
               ["not", "an", "object"]]
        for b in bad:
            self.assertEqual(req("erp", "POST", "/api/orders", b)[0], 400, b)
            self.assertEqual(req("www", "POST", "/api/orders", b)[0], 400, b)
        self.assertEqual(req("erp", "POST", "/api/orders", raw=b"{nope")[0], 400)
        self.assertEqual(req("erp", "POST", "/api/orders", raw=b"x" * 5000)[0], 413)
        self.assertEqual(req("erp", "POST", "/api/stock", {"Product-A": -1})[0], 400)
        # malformed / negative Content-Length
        for cl in ("-5", "abc"):
            with socket.create_connection(("127.0.0.1", PORTS["erp"]), timeout=5) as c:
                c.sendall(f"POST /api/orders HTTP/1.1\r\nHost: x\r\nContent-Length: {cl}\r\n\r\n".encode())
                self.assertIn(b" 400 ", c.recv(200), cl)
        self.assertEqual(req("wms", "POST", "/api/pick", {"order_id": "1"})[0], 400)

    def test_6_static_and_traversal(self):
        with urllib.request.urlopen(URL["www"] + "/", timeout=5) as r:
            self.assertIn(b"test", r.read())
        for p in ("/../bizapp.py", "/%2e%2e/etc/passwd", "/nope.html"):
            self.assertEqual(req("www", "GET", p)[0], 404, p)


if __name__ == "__main__":
    unittest.main()
