#!/usr/bin/env python3
"""test-azam-skins.py — Automated Dry & Live Chrome+Firefox Visual E2E for Azam/Customization.

Tests:
  --dry                         Tests install-azam-skins.py (--apply, --check, --rollback, surgical HTML preservation) in a temp rootfs.
  --live <https://host>         Runs Chrome CDP + Firefox Marionette E2E against live PNetLab:
                                  1. Untouched stock Dark theme check (zero .azam-brand-halo, zero data-azam-skin)
                                  2. Selecting each of the 7 Studio skins in Platform -> System -> Themes
                                  3. Verifying /login/ L2 mesh + circular uncropped portrait halo + eye toggle + segmented pill
                                  4. Verifying /main/#/system + temporary lab /lab/topology (zero backdrop-filter, zero infinite loops)
                                  5. Verifying /console/console.html synced palette tokens
                                  6. Reverting back to stock theme and verifying clean restoration
                                  7. Saving Chrome & Firefox PNG snapshots into ~/Desktop/Tests/16-Azam-Studio-Skins/
"""

import argparse
import base64
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.join(SCRIPT_DIR, "install-azam-skins.py")

SKINS = [
    ("obsidian-linear", "Obsidian Linear", "rgb(12, 12, 15)"),
    ("cobalt-synth", "Royal Cobalt Blue", "rgb(6, 21, 51)"),
    ("oled-steel", "OLED Steel", "rgb(0, 0, 0)"),
    ("violet-cyber", "Violet Cyber Horizon", "rgb(7, 5, 20)"),
    ("crimson-ops", "Crimson Telemetry", "rgb(10, 6, 8)"),
    ("amber-forge", "Sunset Amber Forge", "rgb(13, 10, 7)"),
    ("acid-matrix", "Tactical Lime NOC", "rgb(7, 12, 4)"),
]


def find_chrome():
    for cand in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ):
        if os.path.isfile(cand):
            return cand
    return None


def find_firefox():
    for cand in (
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        "/usr/bin/firefox",
    ):
        if os.path.isfile(cand):
            return cand
    return None


class SimpleCDP:
    def __init__(self, ws_url):
        import re
        m = re.match(r"^ws://([^:/]+):(\d+)(/.*)$", ws_url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=35)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP closed")
            buf += chunk
        self._extra = buf.split(b"\r\n\r\n", 1)[1]
        self._mid = 0

    def _recv_exact(self, n):
        out = bytearray()
        if self._extra:
            take = min(n, len(self._extra))
            out.extend(self._extra[:take])
            self._extra = self._extra[take:]
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise EOFError("CDP socket closed")
            out.extend(chunk)
        return bytes(out)

    def _send(self, text):
        data = text.encode("utf-8")
        mask = os.urandom(4)
        hdr = bytearray([0x81])
        ln = len(data)
        if ln < 126:
            hdr.append(0x80 | ln)
        elif ln < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", ln))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", ln))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(hdr) + masked)

    def _recv(self):
        while True:
            b1, b2 = self._recv_exact(2)
            op = b1 & 0x0F
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if (b2 & 0x80) else b""
            payload = self._recv_exact(ln)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 0x8:
                raise EOFError("CDP closed")
            if op in (0x1, 0x2):
                return payload.decode("utf-8", errors="replace")

    def call(self, method, params=None):
        self._mid += 1
        mid = self._mid
        self._send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self._recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method}: {msg['error']}")
                return msg.get("result", {})

    def eval_async(self, body):
        expr = f"(async () => {{ {body} }})()"
        res = self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if "exceptionDetails" in res:
            raise RuntimeError(f"Chrome JS exception: {json.dumps(res['exceptionDetails'])}")
        return res.get("result", {}).get("value")

    def shot(self, out_path):
        res = self.call("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True})
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(res["data"]))


class MarionetteClient:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=25)
        self.buf = b""
        self.mid = 0
        self._recv()

    def _recv(self):
        while b":" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("Marionette closed")
            self.buf += chunk
        ln_str, rest = self.buf.split(b":", 1)
        ln = int(ln_str)
        while len(rest) < ln:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("Marionette truncated")
            rest += chunk
        payload, self.buf = rest[:ln], rest[ln:]
        return json.loads(payload.decode("utf-8"))

    def cmd(self, name, params=None):
        self.mid += 1
        frame = json.dumps([0, self.mid, name, params or {}]).encode("utf-8")
        self.sock.sendall(f"{len(frame)}:".encode("ascii") + frame)
        while True:
            msg = self._recv()
            if isinstance(msg, list) and msg[0] == 1 and msg[1] == self.mid:
                if msg[2]:
                    raise RuntimeError(f"Marionette {name}: {msg[2]}")
                return msg[3]

    def eval_async(self, body):
        script = f"""
        const __done = arguments[arguments.length - 1];
        (async () => {{ {body} }})()
          .then(v => __done({{__ok: true, value: v === undefined ? null : v}}))
          .catch(e => __done({{__ok: false, err: (e && e.stack) ? e.stack : String(e)}}));
        """
        res = self.cmd("WebDriver:ExecuteAsyncScript", {"script": script, "args": []}).get("value")
        if not isinstance(res, dict) or not res.get("__ok"):
            raise RuntimeError(f"Firefox JS exception: {res}")
        return res.get("value")

    def shot(self, out_path):
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        b64 = self.cmd("WebDriver:TakeScreenshot", {"full": False})["value"]
        with open(out_path, "wb") as f:
            f.write(base64.b64decode(b64))


class BrowserDriver:
    def __init__(self, kind):
        self.kind = kind
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.proc = None
        self.client = None
        if kind == "chrome":
            exe = find_chrome()
            assert exe, "Chrome binary not found"
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            self.proc = subprocess.Popen(
                [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--ignore-certificate-errors",
                 f"--remote-debugging-port={port}", f"--user-data-dir={self.tmp.name}", "--window-size=1440,900", "about:blank"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            ws = None
            for _ in range(40):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as r:
                        for p in json.loads(r.read().decode()):
                            if p.get("type") == "page" and p.get("webSocketDebuggerUrl"):
                                ws = p["webSocketDebuggerUrl"]
                                break
                except Exception:
                    pass
                if ws:
                    break
                time.sleep(0.25)
            assert ws, "Failed to connect Chrome CDP"
            self.client = SimpleCDP(ws)
            self.client.call("Page.enable")
            self.client.call("Runtime.enable")
            self.client.call("Emulation.setEmulatedMedia", {
                "features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]
            })
        else:
            exe = find_firefox()
            assert exe, "Firefox binary not found"
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            with open(os.path.join(self.tmp.name, "user.js"), "w", encoding="utf-8") as f:
                f.write(f'user_pref("marionette.port", {port});\nuser_pref("marionette.enabled", true);\n')
            self.proc = subprocess.Popen(
                [exe, "-no-remote", "-marionette", "-profile", self.tmp.name, "--window-size=1440,900"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            for _ in range(45):
                try:
                    self.client = MarionetteClient("127.0.0.1", port)
                    break
                except Exception:
                    time.sleep(0.25)
            assert self.client, "Failed to connect Firefox Marionette"
            self.client.cmd("WebDriver:NewSession", {
                "acceptInsecureCerts": True,
                "capabilities": {"alwaysMatch": {"acceptInsecureCerts": True}},
            })
            self.client.cmd("WebDriver:SetWindowRect", {"width": 1440, "height": 900})

    def nav(self, url, wait=2.2):
        if self.kind == "chrome":
            self.client.call("Page.navigate", {"url": url})
        else:
            self.client.cmd("WebDriver:Navigate", {"url": url})
        time.sleep(wait)

    def eval(self, body):
        return self.client.eval_async(body)

    def shot(self, out_dir, name):
        path = os.path.join(out_dir, f"{self.kind}_{name}")
        self.client.shot(path)
        assert os.path.getsize(path) > 5000, f"Screenshot empty: {path}"
        print(f"  [SNAP] {path}")

    def close(self):
        try:
            self.client.sock.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.tmp.cleanup()


def _expected_login_halo_anim(halo, prm):
    return "azam-halo-spin" if (halo == "spin" and not prm) else "none"


def run_dry():
    print("=== Running Azam/Customization DRY Suite ===")
    # AUD-A-007: Verify static-by-default halo animation expectation helper
    assert _expected_login_halo_anim("static", False) == "none"
    assert _expected_login_halo_anim("spin", False) == "azam-halo-spin"
    assert _expected_login_halo_anim("spin", True) == "none"
    assert _expected_login_halo_anim("static", True) == "none"

    with tempfile.TemporaryDirectory() as tmp:
        for sub in (
            "opt/unetlab/html/login",
            "opt/unetlab/html/main",
            "opt/unetlab/html/console",
            "opt/unetlab/html/themes/default",
            "opt/unetlab/html/images/icons",
        ):
            os.makedirs(os.path.join(tmp, sub), exist_ok=True)
        files = {
            "opt/unetlab/html/login/index.html": "<html><head><title>Login</title></head><body></body></html>\n",
            "opt/unetlab/html/main/index.html": "<html><head><title>Main</title></head><body></body></html>\n",
            "opt/unetlab/html/console/console.html": "<html><head><title>Console</title></head><body></body></html>\n",
            "opt/unetlab/html/console/captures.html": "<html><head><title>Captures</title></head><body></body></html>\n",
            "opt/unetlab/html/themes/default/index.html": (
                "<html><head><title>Lab</title></head><body>\n"
                '  <script defer src="/themes/default/js/pnetlab-native-panels-enhancements.js?v=azam-keep"></script>\n'
                "</body></html>\n"
            ),
        }
        for rel, content in files.items():
            with open(os.path.join(tmp, rel), "w", encoding="utf-8", newline="\n") as f:
                f.write(content)

        # 1. --check must fail before apply
        rc = subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=False).returncode
        assert rc != 0, "Expected --check failure before install"

        # 2. --apply succeeds, preserves existing scripts, and deploys custom-icons
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=True)
        for ic in (
            "Cloud-2D-White-S.svg", "Cloud-2D-Blue-S.svg", "Globe-2D-Blue.svg",
            "c_server.svg", "c_server_blue.svg", "c_server_green.svg", "c_server_red.svg",
            "c_server-cluster.svg", "c_server-cluster_blue.svg",
            "c_client.svg", "c_client_blue.svg", "c_user.svg", "c_user_blue.svg",
            "c_vm.svg", "c_vm_blue.svg",
        ):
            ic_p = os.path.join(tmp, "opt/unetlab/html/images/icons", ic)
            assert os.path.isfile(ic_p), f"Missing custom icon after --apply: {ic_p}"
        lab_html = open(os.path.join(tmp, "opt/unetlab/html/themes/default/index.html"), "r", encoding="utf-8").read()
        assert "pnetlab-native-panels-enhancements.js?v=azam-keep" in lab_html
        assert "pnetlab-azam-skins.css" in lab_html and "pnetlab-azam-skins.js" in lab_html
        assert "pnetlab-default-themes.css" in lab_html and "pnetlab-default-themes.js" in lab_html
        for rel_asset in (
            "opt/unetlab/html/assets-common/css/pnetlab-azam-skins.css",
            "opt/unetlab/html/assets-common/js/pnetlab-azam-skins.js",
            "opt/unetlab/html/assets-common/css/pnetlab-default-themes.css",
            "opt/unetlab/html/assets-common/js/pnetlab-default-themes.js",
        ):
            assert os.path.isfile(os.path.join(tmp, rel_asset)), f"Missing asset after --apply: {rel_asset}"

        # 3. Verify --default-skin persistence (including new v1.3.5 skin ID) across a simulated APT hook --apply run
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply", "--default-skin", "acid-matrix"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply"], check=True)
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=True)
        login_html = open(os.path.join(tmp, "opt/unetlab/html/login/index.html"), "r", encoding="utf-8").read()
        assert '<meta name="azam-default-skin" content="acid-matrix">' in login_html, "Default skin meta not persisted!"

        # 4. --rollback removes only Azam/Customization tags and all 4 overlays, keeps Azam/Patches untouched
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--rollback"], check=True)
        lab_after = open(os.path.join(tmp, "opt/unetlab/html/themes/default/index.html"), "r", encoding="utf-8").read()
        assert "pnetlab-native-panels-enhancements.js?v=azam-keep" in lab_after
        assert "pnetlab-azam-skins" not in lab_after
        assert "pnetlab-default-themes" not in lab_after
        for rel_asset in (
            "opt/unetlab/html/assets-common/css/pnetlab-azam-skins.css",
            "opt/unetlab/html/assets-common/js/pnetlab-azam-skins.js",
            "opt/unetlab/html/assets-common/css/pnetlab-default-themes.css",
            "opt/unetlab/html/assets-common/js/pnetlab-default-themes.js",
        ):
            assert not os.path.exists(os.path.join(tmp, rel_asset)), f"Leftover asset after --rollback: {rel_asset}"

        # 5. Satellite role guard skips UI overlay installation cleanly unless --force-satellite is passed
        os.makedirs(os.path.join(tmp, "etc/pnetlab"), exist_ok=True)
        with open(os.path.join(tmp, "etc/pnetlab/role.conf"), "w", encoding="utf-8", newline="\n") as rf:
            rf.write("role = satellite\n")
        sat_rc = subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply"], check=False).returncode
        assert sat_rc == 0, f"Expected RC=0 skip on role=satellite, got {sat_rc}"
        assert not os.path.exists(os.path.join(tmp, "opt/unetlab/html/assets-common/css/pnetlab-azam-skins.css")), "Satellite role must skip UI overlays"
        sat_chk = subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--check"], check=False).returncode
        assert sat_chk == 0, f"Expected RC=0 --check skip on role=satellite, got {sat_chk}"
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--apply", "--force-satellite"], check=True)
        assert os.path.isfile(os.path.join(tmp, "opt/unetlab/html/assets-common/css/pnetlab-azam-skins.css")), "--force-satellite should install overlays"
        subprocess.run([sys.executable, INSTALLER, "--root", tmp, "--rollback"], check=True)

        # 6. AUD-A-008: Verify studio-skin.json preservation, rollback cleanup, and prune-icons failure propagation
        import importlib.util
        import types
        spec = importlib.util.spec_from_file_location("install_azam_skins_mod", INSTALLER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp2:
            for sub in (
                "opt/unetlab/html/login",
                "opt/unetlab/html/main",
                "opt/unetlab/data/eve-pnet",
                "etc/pnetlab",
            ):
                os.makedirs(os.path.join(tmp2, sub), exist_ok=True)
            for hp in ("opt/unetlab/html/login/index.html", "opt/unetlab/html/main/index.html"):
                with open(os.path.join(tmp2, hp), "w", encoding="utf-8", newline="\n") as f:
                    f.write("<html><head></head><body></body></html>\n")
            eve_skin = os.path.join(tmp2, "opt/unetlab/data/eve-pnet/studio-skin.json")
            with open(eve_skin, "w", encoding="utf-8", newline="\n") as f:
                json.dump({"skin": "obsidian-linear", "explicit": True, "login_layout": "split-hero", "login_halo": "spin"}, f)

            orig_rp = mod._rp
            orig_isdir = os.path.isdir
            orig_stage = mod.STAGE_DIR
            orig_apt = mod.APT_HOOK_PATH
            orig_subproc_run = subprocess.run
            fake_prune_rc = [0]
            try:
                mod._rp = lambda _r, p: os.path.join(tmp2, p.lstrip("/").replace("/", os.sep))
                mod.STAGE_DIR = os.path.join(tmp2, "stage")
                mod.APT_HOOK_PATH = os.path.join(tmp2, "apt-hook")
                os.path.isdir = lambda p: False if p in ("/etc/apt/apt.conf.d", "/opt/unetlab/html/images/icons") else orig_isdir(p)

                ok_apply = mod.apply_or_check(root="/", default_skin="crimson-ops", dry_run=False, check_mode=False)
                assert ok_apply is True, "Expected apply_or_check to succeed"
                saved = json.load(open(eve_skin, "r", encoding="utf-8"))
                assert saved["skin"] == "crimson-ops" and saved["explicit"] is True, f"Unexpected skin save: {saved}"
                assert saved.get("login_layout") == "split-hero" and saved.get("login_halo") == "spin", (
                    f"login_layout/login_halo lost on --default-skin: {saved}"
                )

                ok_rb = mod.rollback(root="/", dry_run=False)
                assert ok_rb is True
                after_rb = json.load(open(eve_skin, "r", encoding="utf-8"))
                assert after_rb["skin"] == "" and after_rb["explicit"] is False, f"rollback did not clear skin/explicit: {after_rb}"
                assert after_rb.get("login_layout") == "split-hero" and after_rb.get("login_halo") == "spin", (
                    f"rollback dropped login_layout/login_halo: {after_rb}"
                )

                # Simulate prune-icons.py returning non-zero -> apply_or_check must return False
                os.path.isdir = lambda p: True if p == "/opt/unetlab/html/images/icons" else (False if p == "/etc/apt/apt.conf.d" else orig_isdir(p))
                subprocess.run = lambda *a, **kw: types.SimpleNamespace(returncode=fake_prune_rc[0])
                fake_prune_rc[0] = 1
                ok_fail = mod.apply_or_check(root="/", default_skin=None, dry_run=False, check_mode=False)
                assert ok_fail is False, "apply_or_check must propagate prune-icons.py non-zero exit code"
            finally:
                mod._rp = orig_rp
                mod.STAGE_DIR = orig_stage
                mod.APT_HOOK_PATH = orig_apt
                os.path.isdir = orig_isdir
                subprocess.run = orig_subproc_run
    print("[PASS] DRY suite passed cleanly.")


def run_live(base_url, user, pw, out_dir):
    base = base_url.rstrip("/")
    os.makedirs(out_dir, exist_ok=True)
    temp_lab = "/_AZAM_SKINS_VERIFY.unl"

    for kind in ("chrome", "firefox"):
        print(f"=== Running Live UI Skin Suite on {kind.upper()} ({base}) ===")
        drv = BrowserDriver(kind)
        try:
            # 1. Authenticate cleanly first so we can verify themes & temp lab
            drv.nav(f"{base}/login/", wait=1.8)
            auth = drv.eval(f"""
                const r = await fetch('/api/auth', {{
                    method: 'POST', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ username: {json.dumps(user)}, password: {json.dumps(pw)}, html5: '0' }})
                }});
                localStorage.setItem('pnq.azam.skin', 'none');
                return {{ ok: r.ok, status: r.status }};
            """)
            assert auth["ok"], f"Login failed on {kind}: {auth}"

            # 2. Verify Stock Login untouched when skin = none
            drv.nav(f"{base}/login/", wait=1.8)
            stock_login = drv.eval("""
                return {
                    skinAttr: document.documentElement.getAttribute('data-azam-skin'),
                    halo: !!document.querySelector('.azam-brand-halo'),
                    logoVisible: !!document.getElementById('brand-logo')
                };
            """)
            assert stock_login["skinAttr"] is None and not stock_login["halo"] and stock_login["logoVisible"], f"Stock login contaminated: {stock_login}"
            drv.shot(out_dir, "01_stock_login_untouched.png")

            # 3. Verify System -> Themes mounts 10 stock DOM options (duplicate mint-teal deleted from DOM) + 7 Studio cards cleanly
            drv.nav(f"{base}/main/#/system", wait=2.2)
            sys_info = drv.eval("""
                const opts = document.querySelectorAll('.theme-card .theme-option[data-theme-profile]');
                const visOpts = [...opts].filter(el => getComputedStyle(el).display !== 'none');
                const mt = document.querySelector('.theme-card .theme-option[data-theme-profile="mint-teal"]');
                const studio = document.querySelectorAll('.theme-card .theme-option[data-azam-skin-option]');
                return { stockDomCount: opts.length, stockVisibleCount: visOpts.length, hasMintTeal: !!mt, studioCount: studio.length };
            """)
            assert sys_info["stockDomCount"] == 10 and sys_info["stockVisibleCount"] == 10 and not sys_info["hasMintTeal"] and sys_info["studioCount"] == 7, f"Unexpected theme card counts: {sys_info}"
            drv.shot(out_dir, "02_system_themes_stock_with_studio_cards.png")

            # Create & open temporary 3-node lab cleanly for this browser session
            drv.eval(f"""
                const post = (u, b) => fetch(u, {{
                    method: 'POST', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify(b)
                }}).then(r => r.json().catch(() => ({{}})));
                await fetch('/api/labs', {{
                    method: 'DELETE', credentials: 'same-origin',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: {json.dumps(temp_lab)} }})
                }}).catch(() => ({{}}));
                await post('/api/labs', {{ path: '/', name: '_AZAM_SKINS_VERIFY', version: '1', author: 'e2e' }});
                const op = await post('/api/labs/session/factory/create', {{ path: {json.dumps(temp_lab)} }});
                if (!op || op.code !== 200) throw new Error('Lab open failed: ' + JSON.stringify(op));
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'EDGE-1', left: 260, top: 180, count: 1, icon: 'Router.png' }});
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'CORE-1', left: 540, top: 180, count: 1, icon: 'Switch.png' }});
                await post('/api/labs/session/nodes/add', {{ type: 'vpcs', template: 'vpcs', name: 'BRANCH-1', left: 400, top: 380, count: 1, icon: 'Desktop.png' }});
                await post('/api/labs/session/networks/p2p', {{ name: 'Net_EDGE_CORE', src_id: '1', src_if: 0, dest_id: '2', dest_if: 0 }});
                await post('/api/labs/session/networks/p2p', {{ name: 'Net_CORE_BRANCH', src_id: '2', src_if: 1, dest_id: '3', dest_if: 0 }});
                return true;
            """)

            # 4. Click each Studio skin, verify System -> Themes, Login Halo, Topology Canvas & Console
            for _idx, (skin_id, _label, _expected_rgb) in enumerate(SKINS, start=1):
                drv.nav(f"{base}/main/#/system", wait=1.8)
                clicked = drv.eval(f"""
                    const btn = document.querySelector('[data-azam-skin-option="{skin_id}"]');
                    if (!btn) return null;
                    btn.scrollIntoView({{ block: 'center' }});
                    btn.click();
                    const bg = getComputedStyle(document.body).backgroundColor;
                    const nav = document.querySelector('.sidebar');
                    const blur = nav ? getComputedStyle(nav).backdropFilter : 'none';
                    const stockSel = document.querySelectorAll('.theme-card [data-theme-profile].is-selected').length;
                    return {{
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        selected: btn.classList.contains('is-selected'),
                        stockSel,
                        bg, blur
                    }};
                """)
                assert clicked and clicked["skin"] == skin_id and clicked["selected"] and clicked["stockSel"] == 0, f"Select failed for {skin_id}: {clicked}"
                assert clicked["blur"] in ("", "none", None), f"Option B violation (backdropFilter present): {clicked['blur']}"
                drv.shot(out_dir, f"03_system_{skin_id}.png")

                # Check matching /login/ halo, uncropped image alignment, eye toggle & segmented pill
                drv.nav(f"{base}/login/", wait=1.8)
                login_check = drv.eval("""
                    const halo = document.querySelector('.azam-brand-halo');
                    const inner = document.querySelector('.azam-brand-halo-inner');
                    const logo = document.getElementById('brand-logo');
                    const pw = document.getElementById('password');
                    const eye = document.querySelector('#password-toggle, .pw-toggle');
                    const hBtn = document.querySelector('.azam-seg-btn[data-val="html5"]');
                    const sel = document.getElementById('console-pref');
                    if (!halo || !inner || !logo || !pw || !eye || !hBtn || !sel) return { ok: false };
                    eye.click();
                    const pwShown = pw.type === 'text';
                    eye.click();
                    hBtn.click();
                    const segSynced = sel.value === 'html5';
                    const ringAnim = getComputedStyle(document.querySelector('.azam-brand-halo-ring')).animationName;
                    const ir = inner.getBoundingClientRect();
                    const lr = logo.getBoundingClientRect();
                    const prm = matchMedia('(prefers-reduced-motion: reduce)').matches;
                    return {
                        ok: true,
                        prm,
                        halo: document.documentElement.getAttribute('data-azam-login-halo') || 'static',
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        objectFit: getComputedStyle(logo).objectFit,
                        natW: logo.naturalWidth,
                        natH: logo.naturalHeight,
                        pwShown, segSynced, ringAnim,
                        innerCx: ir.left + ir.width / 2,
                        logoCx: lr.left + lr.width / 2,
                        contained: lr.width <= ir.width + 1 && lr.height <= ir.height + 1
                    };
                """)
                assert login_check["ok"] and login_check["skin"] == skin_id, f"Login skin failed {skin_id}: {login_check}"
                assert login_check["objectFit"] == "contain" and login_check["contained"], f"Logo cropped on {skin_id}: {login_check}"
                assert login_check["pwShown"] and login_check["segSynced"], f"Login widgets broken on {skin_id}: {login_check}"
                expected_anim = _expected_login_halo_anim(login_check["halo"], login_check["prm"])
                assert login_check["ringAnim"] == expected_anim, f"Login halo animation mismatch on {skin_id}: {login_check}"
                drv.shot(out_dir, f"04_login_{skin_id}.png")

                # Verify /lab/topology canvas for all 7 Studio skins (Option B static check)
                drv.nav(f"{base}/lab/topology", wait=2.4)
                topo_check = drv.eval("""
                    const flow = document.querySelector('.pnq-canvas-flow');
                    const btns = document.getElementById('pnq-buttons');
                    const node = document.querySelector('.pnq-node');
                    return {
                        htmlSkin: document.documentElement.getAttribute('data-azam-skin'),
                        flowSkin: flow ? flow.getAttribute('data-azam-skin') : null,
                        nodeCount: document.querySelectorAll('.pnq-node').length,
                        flowAnim: flow ? getComputedStyle(flow).animationName : 'none',
                        btnBlur: btns ? getComputedStyle(btns).backdropFilter : 'none',
                        nodeAnim: node ? getComputedStyle(node).animationName : 'none'
                    };
                """)
                assert topo_check["htmlSkin"] == skin_id and topo_check["flowSkin"] == skin_id, f"Topology skin mismatch: {topo_check}"
                assert topo_check["nodeCount"] >= 3, f"Expected 3 lab nodes rendered, got: {topo_check}"
                assert topo_check["flowAnim"] in ("", "none", None) and topo_check["btnBlur"] in ("", "none", None), f"Option B violation on canvas: {topo_check}"
                assert topo_check["nodeAnim"] in ("", "none", None), f"Node animation violation: {topo_check}"
                drv.shot(out_dir, f"05_topology_{skin_id}.png")

            # Verify /console/console.html with crimson-ops & acid-matrix
            for check_skin in ("crimson-ops", "acid-matrix"):
                drv.nav(f"{base}/main/#/system", wait=1.4)
                drv.eval(f"document.querySelector('[data-azam-skin-option=\"{check_skin}\"]').click();")
                drv.nav(f"{base}/console/console.html", wait=1.6)
                con_check = drv.eval("""
                    return {
                        skin: document.documentElement.getAttribute('data-azam-skin'),
                        bg: getComputedStyle(document.documentElement).backgroundColor
                    };
                """)
                assert con_check["skin"] == check_skin, f"Console skin mismatch: {con_check}"
                drv.shot(out_dir, f"06_console_{check_skin}.png")

            # 5. Revert back to Stock Dark and verify 100% clean revert
            drv.nav(f"{base}/main/#/system", wait=1.6)
            drv.eval("""
                const stock = document.querySelector('.theme-card [data-theme-profile="macos-26-dark"]');
                if (stock) stock.click();
            """)
            time.sleep(0.6)
            reverted = drv.eval("return document.documentElement.getAttribute('data-azam-skin');")
            assert reverted is None, f"Failed to clear data-azam-skin on stock switch: {reverted}"
            drv.shot(out_dir, "07_reverted_stock_dark.png")

            print(f"[PASS] {kind.upper()} verified all checks.")
        finally:
            try:
                drv.nav(f"{base}/main/", wait=0.8)
                drv.eval(f"""
                    const sr = await fetch('/status/api.php?action=sessions', {{ credentials: 'same-origin' }}).then(r => r.json()).catch(() => ({{}}));
                    for (const it of (sr.data || [])) {{
                        if (String(it.path || '').includes('_AZAM_SKINS_VERIFY')) {{
                            await fetch('/api/labs/session/factory/destroy', {{
                                method: 'POST', credentials: 'same-origin',
                                headers: {{ 'Content-Type': 'application/json' }},
                                body: JSON.stringify({{ lab_session: Number(it.session) }})
                            }}).catch(() => ({{}}));
                        }}
                    }}
                    await fetch('/api/labs', {{
                        method: 'DELETE', credentials: 'same-origin',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{ path: {json.dumps(temp_lab)} }})
                    }}).catch(() => ({{}}));
                """)
            except Exception:
                pass
            drv.close()


def run_prune_dry():
    pruner = os.path.join(SCRIPT_DIR, "prune-icons.py")
    assert os.path.isfile(pruner), f"Missing {pruner}"
    with tempfile.TemporaryDirectory() as td:
        icon_dir = os.path.join(td, "opt/unetlab/html/images/icons")
        mono_dir = os.path.join(icon_dir, "mono-dark")
        labs_dir = os.path.join(td, "opt/unetlab/labs")
        tpl_dir = os.path.join(td, "opt/unetlab/html/templates/intel")
        tpl_dev_dir = os.path.join(td, "opt/unetlab/html/templates/device")
        js_dir = os.path.join(td, "opt/unetlab/html/themes/default/js")
        asset_js_dir = os.path.join(td, "opt/unetlab/html/assets-common/js")
        for d in (mono_dir, labs_dir, tpl_dir, tpl_dev_dir, js_dir, asset_js_dir):
            os.makedirs(d, exist_ok=True)
        for fn in ("keep_lab.png", "keep_tpl.png", "keep_device_tpl.png", "keep_json.png", "keep_js_path.png", "drop_old.png", "keep_modern.svg"):
            open(os.path.join(icon_dir, fn), "wb").write(b"x")
        open(os.path.join(mono_dir, "drop_old.png"), "wb").write(b"mono")
        open(os.path.join(labs_dir, "t.unl"), "w", encoding="utf-8").write(
            '<lab><topology><nodes><node id="1" icon="keep_lab.png"/></nodes></topology></lab>'
        )
        open(os.path.join(tpl_dir, "a.yml"), "w", encoding="utf-8").write("icon: keep_tpl.png\n")
        open(os.path.join(tpl_dev_dir, "dev.yml"), "w", encoding="utf-8").write("icon: keep_device_tpl.png\n")
        open(os.path.join(js_dir, "pnetlab-template-icons.json"), "w", encoding="utf-8").write(
            json.dumps({"a": "keep_json.png"})
        )
        open(os.path.join(asset_js_dir, "pnetlab-azam-skins.js"), "w", encoding="utf-8").write(
            'var x = "/images/icons/keep_js_path.png";\n'
        )
        list_p = os.path.join(td, "pruned.txt")
        open(list_p, "w", encoding="utf-8").write(
            "keep_lab.png\nkeep_tpl.png\nkeep_device_tpl.png\nkeep_json.png\nkeep_js_path.png\ndrop_old.png\n"
        )
        r = subprocess.run([sys.executable, pruner, "--root", td, "--list", list_p, "--apply", "--no-backup"], check=False)
        assert r.returncode == 0, f"prune-icons --apply failed rc={r.returncode}"
        assert not os.path.exists(os.path.join(icon_dir, "drop_old.png")), "drop_old.png should be deleted"
        for kept in ("keep_lab.png", "keep_tpl.png", "keep_device_tpl.png", "keep_json.png", "keep_js_path.png", "keep_modern.svg"):
            assert os.path.isfile(os.path.join(icon_dir, kept)), f"{kept} should stay protected"
        assert os.path.isfile(os.path.join(mono_dir, "drop_old.png")), "mono-dark/ must never be touched"
        r2 = subprocess.run([sys.executable, pruner, "--root", td, "--list", list_p, "--check"], check=False)
        assert r2.returncode == 0, f"prune-icons --check failed rc={r2.returncode}"
        # Verify all custom SVGs use explicit px dimensions (prevents Firefox 3D h_() cuboid bug)
        import re
        custom_icons_dir = os.path.join(os.path.dirname(SCRIPT_DIR), "custom-icons")
        for fn in sorted(os.listdir(custom_icons_dir)):
            if fn.endswith(".svg"):
                head = open(os.path.join(custom_icons_dir, fn), "r", encoding="utf-8").read(600)
                assert not re.search(r'\b(?:width|height)\s*=\s*["\'][^"\']*%', head), (
                    f"{fn} uses percentage width/height (breaks Firefox 3D cylinder detection!)"
                )
        # Validate production pruned-icons.txt loads cleanly with zero unsafe entries
        prod_list = os.path.join(os.path.dirname(SCRIPT_DIR), "data", "pruned-icons.txt")
        assert os.path.isfile(prod_list), f"Missing {prod_list}"
        lines = [l.strip() for l in open(prod_list, encoding="utf-8") if l.strip() and not l.startswith("#")]
        assert len(lines) >= 350 and all("/" not in l and "\\" not in l and ".." not in l for l in lines)
    print("[PASS] prune-icons.py DRY suite passed cleanly.")


def run_cdp_dry():
    """Offline Chrome CDP checks for AUD-A-001, AUD-A-002, AUD-A-003, AUD-A-010, AUD-A-012."""
    import http.server
    import threading

    chrome_exe = find_chrome()
    assert chrome_exe, "Chrome binary required for CDP dry checks"
    overlays_dir = os.path.join(os.path.dirname(SCRIPT_DIR), "overlays")
    state = {
        "skin_get": {"ok": True, "data": {"skin": "", "login_layout": "split-hero", "login_halo": "spin"}},
        "login_hits": 0,
        "posts": [],
    }
    state_lock = threading.Lock()

    login_html = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Login</title>
  <link rel="stylesheet" href="/assets-common/css/pnetlab-azam-skins.css">
  <link rel="stylesheet" href="/assets-common/css/pnetlab-default-themes.css">
  <script src="/assets-common/js/pnetlab-azam-skins.js"></script>
  <script src="/assets-common/js/pnetlab-default-themes.js"></script>
</head>
<body>
  <div class="login-wrap">
    <div class="login-card">
      <div class="brand">
        <img id="brand-logo" class="brand-logo" src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='64'%3E%3Ccircle cx='32' cy='32' r='28' fill='%2338bdf8'/%3E%3C/svg%3E">
        <span class="brand-text">PNETLab</span>
      </div>
      <p id="login-header" class="login-header">Sign in</p>
      <p id="version-line">Version <span id="version-value">8.4.7</span></p>
      <p id="default-account" class="default-account">Default: admin / pnet</p>
      <form id="login-form">
        <input id="username" type="text">
        <input id="password" type="password">
        <button id="password-toggle" type="button" class="pw-toggle"></button>
        <select id="console-pref"><option value="native">Native</option><option value="html5">HTML5</option></select>
        <button type="submit">Sign in</button>
      </form>
    </div>
    <div class="footnote">PNETLab</div>
  </div>
</body>
</html>
"""

    main_html = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Main</title>
  <link rel="stylesheet" href="/assets-common/css/pnetlab-azam-skins.css">
  <link rel="stylesheet" href="/assets-common/css/pnetlab-default-themes.css">
  <script>
    window.PnqApp = { isAdmin: true, toast: function () {} };
    window.PnqTheme = { read: function () { return document.documentElement.dataset.themeProfile || 'light'; } };
  </script>
  <script src="/assets-common/js/pnetlab-azam-skins.js"></script>
</head>
<body>
  <aside class="sidebar">
    <a class="nav-item is-active" href="#/system">System</a>
  </aside>
  <main id="view">
    <div class="theme-card">
      <div class="theme-options">
        <button type="button" class="theme-option" data-theme-profile="light">Light</button>
        <button type="button" class="theme-option" data-theme-profile="dark">Dark</button>
      </div>
      <div class="theme-status"></div>
    </div>
  </main>
</body>
</html>
"""

    asset_map = {
        "/assets-common/css/pnetlab-azam-skins.css": ("text/css", os.path.join(overlays_dir, "pnetlab-azam-skins.css")),
        "/assets-common/js/pnetlab-azam-skins.js": ("application/javascript", os.path.join(overlays_dir, "pnetlab-azam-skins.js")),
        "/assets-common/css/pnetlab-default-themes.css": ("text/css", os.path.join(overlays_dir, "pnetlab-default-themes.css")),
        "/assets-common/js/pnetlab-default-themes.js": ("application/javascript", os.path.join(overlays_dir, "pnetlab-default-themes.js")),
    }

    class MockHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in asset_map:
                ctype, fpath = asset_map[path]
                data = open(fpath, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", f"{ctype}; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path in ("/login", "/login/"):
                with state_lock:
                    state["login_hits"] += 1
                data = login_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path in ("/main", "/main/"):
                data = main_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/ext/studio-skin":
                with state_lock:
                    data = json.dumps(state["skin_get"]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/ext/studio-skin":
                ln = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(ln) if ln > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                # Delay login_layout POST longer than login_halo POST to exercise out-of-order completion (AUD-A-010)
                if "login_layout" in payload:
                    time.sleep(0.14)
                elif "login_halo" in payload:
                    time.sleep(0.02)
                with state_lock:
                    state["posts"].append(payload)
                data = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(404)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    drv = None
    try:
        print("=== Running Chrome CDP DRY Checks (AUD-A-001/002/003/010/012) ===")
        drv = BrowserDriver("chrome")

        # AUD-A-002 & AUD-A-010 & AUD-A-012 on /main/#/system
        drv.nav(f"{base}/main/#/system", wait=0.7)
        picker_res = drv.eval("""
            const splitBtn = document.querySelector('#azam-login-picker [data-azam-login-layout-btn="split-hero"]');
            const wideBtn = document.querySelector('#azam-login-picker [data-azam-login-layout-btn="wide-centered"]');
            const haloChk = document.getElementById('azam-login-halo-static');
            return {
                hasPicker: !!document.getElementById('azam-login-picker'),
                splitActive: !!(splitBtn && splitBtn.classList.contains('is-active') && splitBtn.getAttribute('aria-pressed') === 'true'),
                wideActive: !!(wideBtn && wideBtn.classList.contains('is-active')),
                haloChecked: haloChk ? haloChk.checked : null,
                lsLayout: localStorage.getItem('pnq.azam.loginLayout'),
                lsHalo: localStorage.getItem('pnq.azam.loginHalo')
            };
        """)
        assert picker_res["hasPicker"] and picker_res["splitActive"] and not picker_res["wideActive"], f"AUD-A-002 picker failed: {picker_res}"
        assert picker_res["haloChecked"] is False, f"AUD-A-002 halo check failed: {picker_res}"
        assert picker_res["lsLayout"] == "split-hero" and picker_res["lsHalo"] == "spin", f"AUD-A-002 localStorage failed: {picker_res}"

        # AUD-A-012: .nav-item.is-active styled under built-in light theme (no data-azam-skin)
        nav_style = drv.eval("""
            localStorage.setItem('pnq.azam.skin', 'none');
            AzamSkins.set('');
            document.documentElement.setAttribute('data-theme-profile', 'light');
            const nav = document.querySelector('.nav-item.is-active');
            const cs = getComputedStyle(nav);
            return {
                hasSkin: document.documentElement.hasAttribute('data-azam-skin'),
                bg: cs.backgroundColor,
                fg: cs.color
            };
        """)
        assert not nav_style["hasSkin"] and nav_style["bg"] == "rgb(15, 118, 110)" and nav_style["fg"] == "rgb(255, 255, 255)", (
            f"AUD-A-012 .nav-item.is-active style mismatch: {nav_style}"
        )

        # AUD-A-010: rapid back-to-back setLoginLayout + setLoginHalo with out-of-order server replies
        seq_res = drv.eval("""
            window.__okLay = false;
            window.__okHalo = false;
            AzamSkins.setLoginLayout('classic', { persistServer: true, onSuccess: () => { window.__okLay = true; } });
            AzamSkins.setLoginHalo('static', { persistServer: true, onSuccess: () => { window.__okHalo = true; } });
            await new Promise(r => setTimeout(r, 400));
            const ml = document.querySelector('meta[name="azam-login-layout"]');
            const mh = document.querySelector('meta[name="azam-login-halo"]');
            return {
                okLay: window.__okLay,
                okHalo: window.__okHalo,
                lsLaySrv: localStorage.getItem('pnq.azam.loginLayout.server'),
                lsHaloSrv: localStorage.getItem('pnq.azam.loginHalo.server'),
                metaLay: ml ? ml.getAttribute('content') : null,
                metaHalo: mh ? mh.getAttribute('content') : null
            };
        """)
        assert seq_res["okLay"] and seq_res["okHalo"], f"AUD-A-010 callback dropped: {seq_res}"
        assert seq_res["lsLaySrv"] == "classic" and seq_res["lsHaloSrv"] == "static", f"AUD-A-010 server sync dropped: {seq_res}"
        assert seq_res["metaLay"] == "classic" and seq_res["metaHalo"] == "static", f"AUD-A-010 meta dropped: {seq_res}"

        # AUD-A-001 (Studio split-hero): seed Studio skin + split-hero, navigate to /login/
        drv.eval("""
            localStorage.setItem('pnq.azam.skin', 'obsidian-linear');
            localStorage.setItem('pnq.azam.loginLayout', 'split-hero');
            localStorage.setItem('pnq.azam.loginLayout.server', 'split-hero');
        """)
        drv.nav(f"{base}/login/", wait=0.6)
        split_studio = drv.eval("""
            const cards = [...document.querySelectorAll('.login-card')];
            window.__preStorageReloadMarker = 'alive';
            return {
                active: document.body.classList.contains('azam-login-active'),
                skin: document.documentElement.getAttribute('data-azam-skin'),
                layout: document.documentElement.getAttribute('data-azam-login-layout'),
                cardCount: cards.length,
                allInsidePane: cards.length === 1 && cards.every(c => !!c.closest('.azam-login-pane')),
                orphanedInWrap: document.querySelectorAll('.login-wrap > .login-card').length,
                formInsideCard: !!document.querySelector('.azam-login-pane .login-card #login-form')
            };
        """)
        assert split_studio["active"] and split_studio["skin"] == "obsidian-linear" and split_studio["layout"] == "split-hero", split_studio
        assert split_studio["allInsidePane"] and split_studio["orphanedInWrap"] == 0 and split_studio["formInsideCard"], (
            f"AUD-A-001 Studio split-hero card orphaned: {split_studio}"
        )

        # AUD-A-003: storage event clearing pnq.azam.skin on /login/ must reload cleanly into default login
        with state_lock:
            hits_before = state["login_hits"]
        drv.eval("""
            localStorage.setItem('pnq.azam.skin', 'none');
            window.dispatchEvent(new StorageEvent('storage', {
                key: 'pnq.azam.skin',
                oldValue: 'obsidian-linear',
                newValue: 'none',
                storageArea: localStorage
            }));
        """)
        time.sleep(0.9)
        with state_lock:
            hits_after = state["login_hits"]
        after_reload = drv.eval("""
            const cards = [...document.querySelectorAll('.login-card')];
            return {
                marker: window.__preStorageReloadMarker || null,
                studioActive: document.body.classList.contains('azam-login-active'),
                defaultActive: document.body.classList.contains('azam-default-login'),
                skin: document.documentElement.getAttribute('data-azam-skin'),
                orphans: document.querySelectorAll('.azam-login-mesh, .azam-login-svg, .azam-brand-halo').length,
                allInsidePane: cards.length === 1 && cards.every(c => !!c.closest('.azam-login-pane'))
            };
        """)
        assert hits_after > hits_before and after_reload["marker"] is None, f"AUD-A-003 did not reload /login/: hits={hits_before}->{hits_after}, {after_reload}"
        assert not after_reload["studioActive"] and after_reload["defaultActive"] and after_reload["skin"] is None, after_reload
        assert after_reload["orphans"] == 0 and after_reload["allInsidePane"], f"AUD-A-001/003 default split-hero failed: {after_reload}"

        print("[PASS] Chrome CDP DRY checks passed cleanly.")
    finally:
        if drv is not None:
            drv.close()
        srv.shutdown()
        srv.server_close()


def main():
    p = argparse.ArgumentParser(description="Azam/Customization Dry & Live Browser Test Runner")
    p.add_argument("--dry", action="store_true", help="Run offline installer/check/rollback tests")
    p.add_argument("--live", default="", help="Base HTTPS URL of live PNetLab appliance")
    p.add_argument("--user", default="admin")
    p.add_argument("--password", default="pnet")
    p.add_argument("--out", default=os.path.expanduser(r"~/Desktop/Tests/16-Azam-Studio-Skins"))
    args = p.parse_args()

    if not args.dry and not args.live:
        args.dry = True
    if args.dry:
        run_dry()
        run_prune_dry()
        run_cdp_dry()
    if args.live:
        run_live(args.live, args.user, args.password, args.out)


if __name__ == "__main__":
    main()
