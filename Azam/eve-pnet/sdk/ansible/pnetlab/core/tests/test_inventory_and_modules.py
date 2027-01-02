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
from plugins.modules import (  # noqa: E402
    cli_command,
    config_push,
    link_condition,
    wireless_model,
    wireless_move,
    wireless_truth_poller,
    yaml_export,
    yaml_import,
)


class _Mock(BaseHTTPRequestHandler):
    captured = []

    def log_message(self, format, *args):
        return

    def _ok(self, data):
        raw = json.dumps({"data": data}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _text(self, code, body, ctype="application/x-yaml; charset=utf-8"):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/v2/sessions/1/layer3_addresses":
            self._ok([{"node_id": "r1", "mac": "aa:bb:cc:dd:ee:01", "ipv4": ["10.0.0.1"]}])
        elif self.path == "/api/v2/labs/lab-42/export?format=cml-yaml":
            self._text(200, "lab:\n  title: demo\nnodes: []\n")
        else:
            self._ok({})

    def _read_body(self):
        n = int(self.headers.get("Content-Length") or "0")
        return self.rfile.read(n) if n > 0 else b""

    def do_PUT(self):
        self._read_body()
        self._ok({"updated": True, "path": self.path})

    def do_PATCH(self):
        self._read_body()
        self._ok({"toggled": True})

    def do_POST(self):
        raw = self._read_body()
        _Mock.captured.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "body": raw.decode("utf-8", errors="replace"),
            }
        )
        if self.path.startswith("/api/v2/labs/import"):
            self._ok({"id": "lab-99", "name": "demo"})
        elif self.path == "/api/v2/sessions/1/nodes/1/cli":
            self._ok({"id": "job-1", "status": "completed", "results": [{"cmd": "show version", "raw": "ok"}]})
        else:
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

    def test_cli_config_and_yaml_modules(self):
        _Mock.captured.clear()

        res_cli = cli_command.execute({
            "url": self.url,
            "token": "pnl_pat_x",
            "session_id": "1",
            "node_id": "1",
            "commands": ["show version"],
            "vendor": "eos",
        })
        self.assertTrue(res_cli["changed"])
        cli_req = json.loads(_Mock.captured[-1]["body"])
        self.assertEqual(cli_req["driver"], "eos")
        self.assertEqual(cli_req["mode"], "exec")
        self.assertNotIn("vendor", cli_req)

        res_cfg = config_push.execute({
            "url": self.url,
            "token": "pnl_pat_x",
            "session_id": "1",
            "node_id": "1",
            "config_lines": ["hostname R1"],
            "vendor": "iosxe",
        })
        self.assertTrue(res_cfg["changed"])
        cfg_req = json.loads(_Mock.captured[-1]["body"])
        self.assertEqual(cfg_req["driver"], "iosxe")
        self.assertEqual(cfg_req["mode"], "config")
        self.assertNotIn("vendor", cfg_req)

        raw_yaml = "lab:\n  name: campus\n"
        res_imp = yaml_import.execute({
            "url": self.url,
            "token": "pnl_pat_x",
            "spec": raw_yaml,
            "format": "pnet-yaml",
        })
        self.assertTrue(res_imp["changed"])
        imp_rec = _Mock.captured[-1]
        self.assertEqual(imp_rec["path"], "/api/v2/labs/import?format=pnet-yaml")
        self.assertEqual(imp_rec["content_type"], "application/x-yaml")
        self.assertEqual(imp_rec["body"], raw_yaml)

        res_exp = yaml_export.execute({
            "url": self.url,
            "token": "pnl_pat_x",
            "lab_id": "lab-42",
            "format": "cml-yaml",
        })
        self.assertFalse(res_exp["changed"])
        self.assertEqual(res_exp["result"], "lab:\n  title: demo\nnodes: []\n")

    def test_ci_templates_yaml_and_pnetctl_flags(self):
        sdk_dir = os.path.abspath(os.path.join(CORE_DIR, "..", "..", ".."))
        ci_dir = os.path.join(sdk_dir, "ci-templates")
        for fname in ("github-actions-pnetlab-ci.yml", "gitlab-ci-pnetlab.yml"):
            fpath = os.path.join(ci_dir, fname)
            with open(fpath, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertNotIn("\t", content, f"{fname} must not contain tabs")
            self.assertNotIn("\r\n", content, f"{fname} must use LF line endings")
            self.assertIn("validate", content)
            self.assertIn('-spec "$LAB_SPEC"', content)
            self.assertIn("-junit-file junit-pnetlab.xml", content)
            self.assertNotIn('--spec "$LAB_SPEC"', content)
            self.assertNotIn("--junit junit-pnetlab.xml", content)
            # Basic structural YAML validation (colon keys or list items, 2-space indents)
            for lineno, line in enumerate(content.splitlines(), 1):
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip(" "))
                self.assertEqual(indent % 2, 0, f"{fname}:{lineno} odd indentation")

        with open(os.path.join(ci_dir, "README.md"), "r", encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn('-spec "$LAB_SPEC"', readme)
        self.assertIn("-junit-file junit-pnetlab.xml", readme)
        self.assertNotIn("--junit junit-pnetlab.xml", readme)


if __name__ == "__main__":
    unittest.main()
