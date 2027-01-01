from __future__ import annotations
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from pnetlab_py import PNetLabClient, RateLimitError, ScopeDeniedError
from pnetlab_py.cml_compat import ClientLibrary


class _MockAPI(BaseHTTPRequestHandler):
    rate_calls = 0

    def log_message(self, format, *args):
        return

    def _send(self, code: int, obj: object, headers: dict[str, str] | None = None):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        if headers:
            for k, v in headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v2/openapi.json":
            self._send(200, {"data": {"openapi": "3.1.0", "paths": {}}})
        elif self.path == "/api/v2/wireless/links/1":
            self._send(200, {"data": [{"ap_id": "ap1", "sta_id": "sta1", "rssi_dl_dbm": -58.0, "snr_db": 37.0, "truth_verified": True, "divergence_flag": False}]})
        elif self.path.startswith("/api/v2/jobs") or self.path == "/api/v2/wireless/truth/1/poller":
            self._send(200, {"data": []})
        elif self.path == "/api/v2/tokens":
            _MockAPI.rate_calls += 1
            if _MockAPI.rate_calls == 1:
                self._send(429, {"error": {"code": "rate_limited", "message": "slow down"}}, {"Retry-After": "0"})
                return
            self._send(200, {"data": [{"id": "t1", "name": "ci", "prefix": "pnl_pat_12345678", "scopes": ["labs:read"]}]})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "nope"}})

    def do_PUT(self):
        if self.path == "/api/v2/wireless/path-loss-model/1":
            self._send(403, {"error": {"code": "insufficient_scope", "message": "need wireless:write"}})
        else:
            self._send(200, {"data": {"ok": True}})

    def do_PATCH(self):
        self._send(200, {"data": {"ok": True}})

    def do_POST(self):
        if self.path == "/api/v2/labs/size":
            self._send(200, {"data": {"raw_ram_mb": 6144, "ksm_estimated_ram_mb": 2088, "total_vcpu": 2, "fits": True}})
        elif self.path.startswith("/api/v2/labs/import"):
            self._send(201, {"data": {"id": "lab-42"}})
        else:
            self._send(200, {"data": {"ok": True}})


class TestPNetLabPythonSDK(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = HTTPServer(("127.0.0.1", 0), _MockAPI)
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_client_flows_and_errors(self):
        _MockAPI.rate_calls = 0
        c = PNetLabClient(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret", max_retries=2)
        self.assertEqual(c.openapi()["openapi"], "3.1.0")
        toks = c.list_tokens()
        self.assertEqual(len(toks), 1)
        self.assertEqual(toks[0].id, "t1")
        links = c.list_wireless_links("1")
        self.assertEqual(links[0].ap_id, "ap1")
        self.assertTrue(links[0].truth_verified)
        with self.assertRaises(ScopeDeniedError):
            c.set_wireless_model("1", {"channel_width_mhz": 80})
        # Verify newly added full-parity wrappers invoke expected endpoints cleanly.
        self.assertEqual(c.bootstrap_session("1", [{"id": "1", "hostname": "R1"}])["ok"], True)
        self.assertEqual(c.set_link_condition("1", "1", {"enabled": True, "delay_ms": 20})["ok"], True)
        self.assertEqual(c.toggle_link_condition("1", "1", False)["ok"], True)
        self.assertEqual(c.post_wireless_truth("1", "2", authorized=False)["ok"], True)
        self.assertEqual(c.get_wireless_truth_poller("1"), [])
        self.assertEqual(c.set_wireless_truth_poller("1", "2", interval_s=15, enabled=True)["ok"], True)
        self.assertEqual(c.list_jobs(session_id="1", status="interrupted"), [])
        self.assertEqual(c.create_webhook("http://127.0.0.1:9999/hook", "sec")["ok"], True)
        self.assertEqual(c.test_token("t1", "GET", "/api/v2/tokens")["ok"], True)

    def test_cml_compat_shim(self):
        lib = ClientLibrary(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret")
        sz = lib.size_lab("lab: {}")
        self.assertEqual(sz["ksm_estimated_ram_mb"], 2088)
        lab = lib.import_lab("lab: {}")
        self.assertEqual(lab.id, "lab-42")


if __name__ == "__main__":
    unittest.main()
