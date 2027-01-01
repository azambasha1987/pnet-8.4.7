from __future__ import annotations
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

CORE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, CORE_DIR)

from plugins.inventory.inventory import build_inventory  # noqa: E402
from plugins.modules import link_condition, wireless_model, wireless_move, wireless_truth_poller  # noqa: E402


class _Mock(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _ok(self, data):
        raw = json.dumps({"data": data}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v2/sessions/1/layer3_addresses":
            self._ok([{"node_id": "r1", "mac": "aa:bb:cc:dd:ee:01", "ipv4": ["10.0.0.1"]}])
        else:
            self._ok({})

    def _drain(self):
        n = int(self.headers.get("Content-Length") or "0")
        if n > 0:
            self.rfile.read(n)

    def do_PUT(self):
        self._drain()
        self._ok({"updated": True, "path": self.path})

    def do_PATCH(self):
        self._drain()
        self._ok({"toggled": True})

    def do_POST(self):
        self._drain()
        self._ok({"moved": True})


class TestAnsibleCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = HTTPServer(("127.0.0.1", 0), _Mock)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_port}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_inventory_and_modules(self):
        inv = build_inventory(self.url, "pnl_pat_x", "1")
        self.assertEqual(inv["pnetlab"]["hosts"], ["r1"])
        self.assertEqual(inv["_meta"]["hostvars"]["r1"]["ansible_host"], "10.0.0.1")

        self.assertTrue(link_condition.execute({"url": self.url, "session_id": "1", "link_id": "2", "toggle_only": False})["changed"])
        self.assertTrue(wireless_model.execute({"url": self.url, "session_id": "1", "model": {"channel_width_mhz": 80}})["changed"])
        self.assertTrue(wireless_move.execute({"url": self.url, "session_id": "1", "node_id": "sta1", "left": 50, "top": 60})["changed"])
        self.assertTrue(wireless_truth_poller.execute({"url": self.url, "session_id": "1", "node_id": "2", "interval_s": 10, "enabled": True})["changed"])


if __name__ == "__main__":
    unittest.main()
