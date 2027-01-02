from __future__ import annotations
import asyncio
import datetime
import email.utils
import gc
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from pnetlab_py import AsyncPNetLabClient, JobStatus, PNetLabClient, PNetLabError, RateLimitError, ScopeDeniedError, wait_for_job
from pnetlab_py.cml_compat import ClientLibrary


class _MockAPI(BaseHTTPRequestHandler):
    rate_calls = 0
    http_date_calls = 0
    job_polls = 0
    last_cli_body = None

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

    def _read_body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or "0")
        return self.rfile.read(n) if n > 0 else b""

    def do_GET(self):
        if self.path == "/api/v2/openapi.json":
            self._send(200, {"data": {"openapi": "3.1.0", "paths": {}}})
        elif self.path == "/api/v2/wireless/links/1":
            self._send(200, {"data": [{"ap_id": "ap1", "sta_id": "sta1", "rssi_dl_dbm": -58.0, "snr_db": 37.0, "truth_verified": True, "divergence_flag": False}]})
        elif self.path == "/api/v2/jobs/job-go-1":
            _MockAPI.job_polls += 1
            if _MockAPI.job_polls == 1:
                self._send(200, {"data": {"id": "job-go-1", "status": "running", "results": []}})
            else:
                self._send(200, {
                    "data": {
                        "id": "job-go-1",
                        "status": "completed",
                        "results": [
                            {"cmd": "show version", "raw": "Cisco IOSv 15.9", "parsed": {"version": "15.9"}},
                            {"cmd": "show hostname", "raw": "R1", "parsed": {"hostname": "R1"}},
                        ],
                    }
                })
        elif self.path == "/api/v2/jobs/job-int-1":
            self._send(200, {"data": {"id": "job-int-1", "status": "interrupted", "error": "pnet-extd restarted"}})
        elif self.path.startswith("/api/v2/jobs") or self.path == "/api/v2/wireless/truth/1/poller":
            self._send(200, {"data": []})
        elif self.path == "/api/v2/tokens":
            _MockAPI.rate_calls += 1
            if _MockAPI.rate_calls == 1:
                self._send(429, {"error": {"code": "rate_limited", "message": "slow down"}}, {"Retry-After": "0"})
                return
            self._send(200, {"data": [{"id": "t1", "name": "ci", "prefix": "pnl_pat_12345678", "scopes": ["labs:read"]}]})
        elif self.path == "/api/v2/tokens?all=1":
            _MockAPI.http_date_calls += 1
            past_http_date = email.utils.format_datetime(
                datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=1)
            )
            if _MockAPI.http_date_calls == 1:
                self._send(429, {"error": {"code": "rate_limited", "message": "http-date retry"}}, {"Retry-After": past_http_date})
                return
            self._send(200, {"data": [{"id": "t2", "name": "all", "prefix": "pnl_pat_87654321", "scopes": ["labs:read"]}]})
        else:
            self._send(404, {"error": {"code": "not_found", "message": "nope"}})

    def do_PUT(self):
        self._read_body()
        if self.path == "/api/v2/wireless/path-loss-model/1":
            self._send(403, {"error": {"code": "insufficient_scope", "message": "need wireless:write"}})
        else:
            self._send(200, {"data": {"ok": True}})

    def do_PATCH(self):
        self._read_body()
        self._send(200, {"data": {"ok": True}})

    def do_POST(self):
        raw = self._read_body()
        if self.path == "/api/v2/labs/size":
            self._send(200, {"data": {"node_count": 1, "nominal_vcpu": 2, "nominal_ram_mb": 6144, "estimated_rss_mb": 2088, "saved_ram_mb": 4056}})
        elif self.path.startswith("/api/v2/labs/import"):
            self._send(201, {"data": {"id": "lab-42"}})
        elif self.path == "/api/v2/sessions/1/nodes/1/cli":
            _MockAPI.last_cli_body = json.loads(raw.decode("utf-8"))
            self._send(202, {"data": {"id": "job-go-1", "status": "queued", "results": []}})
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
        gc.collect()

    def test_run_cli_job_status_waiter_and_http_date_retry(self):
        _MockAPI.http_date_calls = 0
        _MockAPI.job_polls = 0
        _MockAPI.last_cli_body = None
        c = PNetLabClient(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret", max_retries=2)

        job = c.run_cli("1", "1", ["show version", "show hostname"], vendor="eos", mode="config", parse="textfsm", async_mode=True)
        self.assertEqual(job.id, "job-go-1")
        self.assertEqual(job.state, "queued")
        self.assertEqual(_MockAPI.last_cli_body["driver"], "eos")
        self.assertEqual(_MockAPI.last_cli_body["mode"], "config")
        self.assertEqual(_MockAPI.last_cli_body["parse"], "textfsm")
        self.assertTrue(_MockAPI.last_cli_body["async"])
        self.assertNotIn("vendor", _MockAPI.last_cli_body)

        # Explicit driver overrides vendor
        c.run_cli("1", "1", ["show version"], vendor="ios", driver="nxos")
        self.assertEqual(_MockAPI.last_cli_body["driver"], "nxos")

        # Async wrapper shares same signature
        async def _async_check():
            ac = AsyncPNetLabClient(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret")
            return await ac.run_cli("1", "1", ["show version"], driver="junos", mode="exec")

        ajob = asyncio.run(_async_check())
        self.assertEqual(ajob.id, "job-go-1")
        self.assertEqual(_MockAPI.last_cli_body["driver"], "junos")

        # wait_for_job polls Go status + aggregates results
        done = wait_for_job(c, "job-go-1", timeout_s=5.0, interval_s=0.01)
        self.assertEqual(done.state, "completed")
        self.assertEqual(done.output, "Cisco IOSv 15.9\nR1")
        self.assertEqual(done.parsed, [{"version": "15.9"}, {"hostname": "R1"}])

        # wait_for_job terminates cleanly on interrupted status
        interrupted = wait_for_job(c, "job-int-1", timeout_s=5.0, interval_s=0.01)
        self.assertEqual(interrupted.state, "interrupted")
        self.assertEqual(interrupted.error, "pnet-extd restarted")

        # Single-result and legacy JobStatus.from_dict shapes
        single = JobStatus.from_dict({"id": "j2", "status": "completed", "results": [{"raw": "ok", "parsed": {"k": 1}, "error": ""}]})
        self.assertEqual(single.parsed, {"k": 1})
        self.assertEqual(single.output, "ok")
        legacy = JobStatus.from_dict({"id": "j3", "state": "succeeded", "output": "legacy", "parsed": {"a": 2}})
        self.assertEqual(legacy.state, "succeeded")
        self.assertEqual(legacy.output, "legacy")
        self.assertEqual(legacy.parsed, {"a": 2})

        # HTTP-date Retry-After parses without ValueError and retries cleanly
        toks = c.list_tokens(all_users=True)
        self.assertEqual(toks[0].id, "t2")

        # Force 429 -> RateLimitError and 404 -> PNetLabError to verify HTTPError socket closure (no ResourceWarning)
        _MockAPI.http_date_calls = 0
        c_no_retry = PNetLabClient(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret", max_retries=0)
        with self.assertRaises(RateLimitError):
            c_no_retry.list_tokens(all_users=True)
        with self.assertRaises(PNetLabError):
            c_no_retry._request("GET", "/api/v2/does-not-exist")
        with self.assertRaises(PNetLabError) as pcap_err:
            c_no_retry.download_pcap("1", "missing")
        self.assertEqual(pcap_err.exception.status, 404)
        gc.collect()

    def test_cml_compat_shim(self):
        lib = ClientLibrary(f"http://127.0.0.1:{self.port}", token="pnl_pat_test_secret")
        sz = lib.size_lab("lab: {}")
        self.assertEqual(sz["estimated_rss_mb"], 2088)
        self.assertEqual(lib._client.size_lab("lab: {}").ksm_estimated_ram_mb, 2088)
        lab = lib.import_lab("lab: {}")
        self.assertEqual(lab.id, "lab-42")


if __name__ == "__main__":
    unittest.main()
