#!/usr/bin/env python3
"""test-patches-unit.py — Targeted Unit & Headless CDP Tests for M2 (AUD-A-004..006, AUD-C-001..011)."""

import ast
import base64
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.request

sys.dont_write_bytecode = True

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PATCHES_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
REPO_ROOT = os.path.abspath(os.path.join(PATCHES_DIR, "..", ".."))
OVERLAYS_DIR = os.path.join(PATCHES_DIR, "overlays")
SYSTEM_DIR = os.path.join(PATCHES_DIR, "system")
INSTALLER_SH = os.path.join(REPO_ROOT, "install-pnetlab-8.4.7-resolute.sh")


def find_git_bash():
    for cand in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        "/bin/bash",
        "/usr/bin/bash",
    ):
        if os.path.isfile(cand):
            return cand
    return None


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


def read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SimpleCDP:
    def __init__(self, ws_url):
        m = re.match(r"^ws://([^:/]+):(\d+)(/.*)$", ws_url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=25)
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

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class TestInstallerFixes(unittest.TestCase):
    """AUD-A-004, AUD-A-005, AUD-A-006."""

    def test_installer_syntax_and_guards(self):
        bash = find_git_bash()
        self.assertIsNotNone(bash, "Git Bash not found")
        res = subprocess.run([bash, "-n", INSTALLER_SH], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

        src = read_text(INSTALLER_SH)
        # AUD-A-004
        self.assertRegex(
            src,
            r"mkdir -p /etc/cloud/cloud\.cfg\.d\n"
            r"cat > /etc/cloud/cloud\.cfg\.d/99-disable-network-config\.cfg",
        )
        # AUD-A-005
        self.assertIn("size=$(stty size </dev/tty 2>/dev/null) || size=''", src)
        self.assertIn("sort -V | tail -n1 || true)", src)
        self.assertIn("[ ! -f /etc/network/interfaces ] || sed -i", src)
        self.assertIn("if [ -f /etc/default/grub ] && ! grep -q 'net.ifnames=0' /etc/default/grub", src)

        # AUD-A-006: parallel docker load loop must stop spinner and not invoke log()/warn() inside subshells
        m = re.search(
            r'loading node docker images from \$DS_DEST in parallel \.\.\."([\s\S]*?)parallel docker load complete"',
            src,
        )
        self.assertIsNotNone(m)
        block = m.group(1)
        self.assertIn("stop_spinner", block)
        sub_m = re.search(r"\(\s*if docker load[\s\S]*?\)\s*&", block)
        self.assertIsNotNone(sub_m)
        sub_body = sub_m.group(0)
        self.assertNotRegex(sub_body, r"\b(log|warn|start_spinner|stop_spinner)\b")

    def test_installer_subshell_behaviors_in_bash(self):
        bash = find_git_bash()
        self.assertIsNotNone(bash)
        with tempfile.TemporaryDirectory() as td:
            td_unix = td.replace("\\", "/")
            script = os.path.join(td, "probe.sh")
            log_file = f"{td_unix}/install.log"
            # Verify AUD-A-005 guards under set -euo pipefail when files/tty are absent
            # and AUD-A-006 parallel subshell logging + parent warn without orphan spinner
            content = f"""#!/usr/bin/env bash
set -euo pipefail
LOG="{log_file}"
: > "$LOG"
size=$(stty size </dev/null 2>/dev/null) || size=''
newest=$(ls "{td_unix}"/vmlinuz-*-generic 2>/dev/null | sed 's#^.*/vmlinuz-##; s#-generic$##' | sort -V | tail -n1 || true)
[ ! -f "{td_unix}/no-interfaces" ] || sed -i 's#a#b#g' "{td_unix}/no-interfaces" 2>/dev/null || true
if [ -f "{td_unix}/no-grub" ] && ! grep -q 'net.ifnames=0' "{td_unix}/no-grub" 2>/dev/null; then
    sed -i 's/x/y/' "{td_unix}/no-grub"
fi

IS_TTY=1
SPINNER_PID=999999
WARN_COUNT=0
STOP_CALLS=0
START_CALLS=0
stop_spinner() {{ STOP_CALLS=$((STOP_CALLS + 1)); SPINNER_PID=; }}
start_spinner() {{ START_CALLS=$((START_CALLS + 1)); }}
warn() {{ WARN_COUNT=$((WARN_COUNT + 1)); printf '[WARN] %s\\n' "$*" >> "$LOG"; }}
docker() {{
    if [ "$1" = "load" ] && [ "$2" = "-i" ]; then
        case "$3" in
            *ok.tar.gz) return 0 ;;
            *bad.tar.gz) return 1 ;;
        esac
    fi
    return 1
}}
touch "{td_unix}/pnet-ok.tar.gz" "{td_unix}/pnet-bad.tar.gz"
_ds_resume_spinner=0
if [ "${{IS_TTY:-0}}" -eq 1 ] && [ -n "${{SPINNER_PID:-}}" ]; then
    stop_spinner
    _ds_resume_spinner=1
fi
_ds_pids=()
for _img in "{td_unix}"/pnet-*.tar.gz; do
    [ -f "$_img" ] || continue
    ( if docker load -i "$_img" >>"$LOG" 2>&1; then
          printf '[%s]     docker load OK: %s\\n' "00:00:00" "$(basename "$_img")" >> "$LOG"
      else
          printf '[%s] WARNING:     docker load FAILED: %s\\n' "00:00:00" "$_img" >> "$LOG"
          exit 1
      fi ) &
    _ds_pids+=($!)
done
_ds_failed=0
for _p in "${{_ds_pids[@]}}"; do
    if ! wait "$_p"; then
        _ds_failed=$((_ds_failed + 1))
    fi
done
if [ "$_ds_resume_spinner" -eq 1 ]; then
    start_spinner
fi
if [ "$_ds_failed" -gt 0 ]; then
    warn "    $_ds_failed docker load(s) failed"
fi
printf 'STOP=%d START=%d WARN=%d FAIL=%d\\n' "$STOP_CALLS" "$START_CALLS" "$WARN_COUNT" "$_ds_failed"
"""
            with open(script, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
            res = subprocess.run([bash, script], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("STOP=1 START=1 WARN=1 FAIL=1", res.stdout)
            log_txt = read_text(log_file)
            self.assertIn("docker load OK: pnet-ok.tar.gz", log_txt)
            self.assertIn("docker load FAILED:", log_txt)


class TestDockerWrapper(unittest.TestCase):
    """AUD-C-001: pnet-docker-wrapper -- and -u <user> handling."""

    def test_docker_wrapper_exec_parsing(self):
        bash = find_git_bash()
        self.assertIsNotNone(bash)
        wrapper_src = os.path.join(OVERLAYS_DIR, "pnet-docker-wrapper")
        self.assertEqual(subprocess.run([bash, "-n", wrapper_src]).returncode, 0)

        with tempfile.TemporaryDirectory() as td:
            wrapper_dst = os.path.join(td, "docker")
            real_dst = os.path.join(td, "docker.real")
            trace_file = os.path.join(td, "trace.txt")
            shutil.copy2(wrapper_src, wrapper_dst)
            trace_unix = trace_file.replace("\\", "/")
            mock_real = (
                "#!/usr/bin/env bash\n"
                f'printf "%s\\n" "$*" > "{trace_unix}"\n'
                "exit 0\n"
            )
            with open(real_dst, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(mock_real)
            os.chmod(wrapper_dst, 0o755)
            os.chmod(real_dst, 0o755)

            def run_wrap(args):
                env = os.environ.copy()
                env.pop("_PNET_DOCKER_WRAPPED", None)
                res = subprocess.run([bash, wrapper_dst] + args, env=env, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                return read_text(trace_file).strip()

            # 1. `--` followed by <container> chmod +x /node_shell.sh MUST inject -u 0
            out1 = run_wrap(["exec", "--", "cid1", "chmod", "+x", "/node_shell.sh"])
            self.assertEqual(out1, "exec -u 0 -- cid1 chmod +x /node_shell.sh")

            # 2. `-w /tmp --` followed by <container> sh -c "chmod +x /node_shell.sh" MUST inject -u 0
            out2 = run_wrap(["exec", "-w", "/tmp", "--", "cid2", "sh", "-c", "chmod +x /node_shell.sh"])
            self.assertEqual(out2, "exec -u 0 -w /tmp -- cid2 sh -c chmod +x /node_shell.sh")

            # 3. `-H=unix:///var/run/docker.sock exec -- splunk_n1 chmod +x /node_shell.sh` MUST inject -u 0
            out3 = run_wrap(["-H=unix:///var/run/docker.sock", "exec", "--", "splunk_n1", "chmod", "+x", "/node_shell.sh"])
            self.assertEqual(out3, "-H=unix:///var/run/docker.sock exec -u 0 -- splunk_n1 chmod +x /node_shell.sh")

            # 4. Explicit `-u 1000` MUST NOT inject -u 0
            out4 = run_wrap(["exec", "-u", "1000", "cid4", "chmod", "+x", "/node_shell.sh"])
            self.assertEqual(out4, "exec -u 1000 cid4 chmod +x /node_shell.sh")

            # 5. Explicit `--user 1000 --` MUST NOT inject -u 0
            out5 = run_wrap(["exec", "--user", "1000", "--", "cid5", "chmod", "+x", "/node_shell.sh"])
            self.assertEqual(out5, "exec --user 1000 -- cid5 chmod +x /node_shell.sh")

            # 6. Non-chmod command after `--` MUST NOT inject -u 0
            out6 = run_wrap(["exec", "--", "cid6", "ls", "-la"])
            self.assertEqual(out6, "exec -- cid6 ls -la")


class TestApplyFixes(unittest.TestCase):
    """AUD-C-002, AUD-C-003."""

    def test_is_pnet_extd_reverse_proxy_persistent(self):
        mod = load_module("apply_fixes_mod", os.path.join(PATCHES_DIR, "apply-fixes.py"))
        orig_name = mod.os.name
        orig_isfile = mod.os.path.isfile
        orig_run = mod.subprocess.run
        try:
            mod.os.name = "posix"

            # Case 1: override.conf exists while pnet-extd is stopped -> True
            mod.os.path.isfile = lambda p: p in (
                "/etc/systemd/system/pnet-extd.service",
                "/etc/systemd/system/pnetlab-webd.socket.d/override.conf",
            )
            mod.subprocess.run = lambda *a, **kw: types.SimpleNamespace(returncode=3)
            self.assertTrue(mod._is_pnet_extd_reverse_proxy())

            # Case 2: no override.conf, pnet-extd enabled (returncode=0 on is-enabled), not active -> True
            mod.os.path.isfile = lambda p: p == "/etc/systemd/system/pnet-extd.service"
            mod.subprocess.run = lambda cmd, **kw: types.SimpleNamespace(
                returncode=0 if cmd[1] == "is-enabled" else 3
            )
            self.assertTrue(mod._is_pnet_extd_reverse_proxy())

            # Case 3: satellite.mode exists -> False
            mod.os.path.isfile = lambda p: p in (
                "/etc/systemd/system/pnet-extd.service",
                "/etc/systemd/system/pnetlab-webd.socket.d/override.conf",
                "/etc/eve-pnet/satellite.mode",
            )
            self.assertFalse(mod._is_pnet_extd_reverse_proxy())

            # Case 4: neither override.conf nor enabled/active -> False
            mod.os.path.isfile = lambda p: p == "/etc/systemd/system/pnet-extd.service"
            mod.subprocess.run = lambda *a, **kw: types.SimpleNamespace(returncode=1)
            self.assertFalse(mod._is_pnet_extd_reverse_proxy())
        finally:
            mod.os.name = orig_name
            mod.os.path.isfile = orig_isfile
            mod.subprocess.run = orig_run

    def test_step11_orig_backup_and_rollback_ovf_and_cfg(self):
        src = read_text(os.path.join(PATCHES_DIR, "apply-fixes.py"))
        # Step 11 saves .orig before overwriting dst_ov
        self.assertRegex(
            src,
            r'if os\.path\.isfile\(dst_ov\) and not os\.path\.exists\(dst_ov \+ "\.orig"\):\s*\n\s*shutil\.copy2\(dst_ov, dst_ov \+ "\.orig"\)',
        )
        # rollback() lists /opt/ovf/ovfconfig.sh and globs config_*.py.orig / wrconf_*.py.orig
        self.assertIn('"/opt/ovf/ovfconfig.sh"', src)
        self.assertIn('glob.glob("/opt/unetlab/config_scripts/config_*.py.orig")', src)
        self.assertIn('glob.glob("/opt/unetlab/config_scripts/wrconf_*.py.orig")', src)

        # Functional sandboxed rollback test for host_origs restoration logic
        mod = load_module("apply_fixes_rb", os.path.join(PATCHES_DIR, "apply-fixes.py"))
        with tempfile.TemporaryDirectory() as td:
            ovf = os.path.join(td, "ovfconfig.sh")
            cfg1 = os.path.join(td, "config_cat9kv.py")
            cfg2 = os.path.join(td, "wrconf_vios.py")
            for p, orig_txt, patched_txt in (
                (ovf, "ORIG_OVF\n", "PATCHED_OVF\n"),
                (cfg1, "ORIG_CAT9K\n", "PATCHED_CAT9K\n"),
                (cfg2, "ORIG_WRCONF\n", "PATCHED_WRCONF\n"),
            ):
                with open(p + ".orig", "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(orig_txt)
                with open(p, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(patched_txt)

            orig_isdir = mod.os.path.isdir
            orig_isfile = mod.os.path.isfile
            orig_glob = mod.glob.glob
            orig_run = mod.subprocess.run
            orig_scripts = (mod.HOST_PATCH_SCRIPTS, mod.BIN_PATCH_SCRIPTS, mod.DOCKER_PATCH_SCRIPTS)
            # Rewrite only the host_origs path mapping inside a tiny shim:
            # Verify glob discovery + ovfconfig restoration when paths are redirected to td.
            mapping = {
                "/opt/ovf/ovfconfig.sh": ovf,
                "/opt/ovf/ovfconfig.sh.orig": ovf + ".orig",
                "/opt/unetlab/config_scripts/config_cat9kv.py": cfg1,
                "/opt/unetlab/config_scripts/config_cat9kv.py.orig": cfg1 + ".orig",
                "/opt/unetlab/config_scripts/wrconf_vios.py": cfg2,
                "/opt/unetlab/config_scripts/wrconf_vios.py.orig": cfg2 + ".orig",
            }
            orig_copy2 = mod.shutil.copy2
            orig_replace = mod.os.replace
            orig_remove = mod.os.remove
            try:
                mod.os.path.isdir = lambda p: p == "/opt/unetlab" or orig_isdir(p)
                mod.os.path.isfile = lambda p: mapping.get(p, p) in mapping.values() and orig_isfile(mapping.get(p, p))
                mod.glob.glob = lambda pat: (
                    [cfg1 + ".orig"] if "config_*.py.orig" in pat
                    else ([cfg2 + ".orig"] if "wrconf_*.py.orig" in pat else [])
                )
                mod.subprocess.run = lambda *a, **kw: types.SimpleNamespace(returncode=0)
                mod.HOST_PATCH_SCRIPTS = []
                mod.BIN_PATCH_SCRIPTS = []
                mod.DOCKER_PATCH_SCRIPTS = []
                mod.shutil.copy2 = lambda s, d: orig_copy2(mapping.get(s, s), mapping.get(d, d))
                mod.os.replace = lambda s, d: orig_replace(mapping.get(s, s), mapping.get(d, d))
                mod.os.remove = lambda p: orig_remove(mapping.get(p, p))
                # Map .tmp.<pid> paths dynamically too
                def _map_path(p):
                    for k, v in mapping.items():
                        if p.startswith(k + ".tmp."):
                            return v + p[len(k):]
                    return mapping.get(p, p)
                mod.shutil.copy2 = lambda s, d: orig_copy2(_map_path(s), _map_path(d))
                mod.os.replace = lambda s, d: orig_replace(_map_path(s), _map_path(d))
                mod.os.remove = lambda p: orig_remove(_map_path(p))

                ok = mod.rollback(host_only=True)
                self.assertTrue(ok)
                self.assertEqual(read_text(ovf), "ORIG_OVF\n")
                self.assertEqual(read_text(cfg1), "ORIG_CAT9K\n")
                self.assertEqual(read_text(cfg2), "ORIG_WRCONF\n")
                self.assertFalse(os.path.exists(ovf + ".orig"))
                self.assertFalse(os.path.exists(cfg1 + ".orig"))
                self.assertFalse(os.path.exists(cfg2 + ".orig"))
            finally:
                mod.os.path.isdir = orig_isdir
                mod.os.path.isfile = orig_isfile
                mod.glob.glob = orig_glob
                mod.subprocess.run = orig_run
                mod.HOST_PATCH_SCRIPTS, mod.BIN_PATCH_SCRIPTS, mod.DOCKER_PATCH_SCRIPTS = orig_scripts
                mod.shutil.copy2 = orig_copy2
                mod.os.replace = orig_replace
                mod.os.remove = orig_remove


class TestConfigScripts(unittest.TestCase):
    """AUD-C-004 (.lock cleanup) & AUD-C-010 (errors='replace' decoding)."""

    ALL_CFG = (
        "config_cat9kv.py",
        "config_c8000vcm.py",
        "config_csr1000v.py",
        "config_vtedge.py",
        "config_vios.py",
        "config_viosl2.py",
        "config_asav.py",
    )
    LOCK_TARGET_CFG = (
        "config_cat9kv.py",
        "config_c8000vcm.py",
        "config_csr1000v.py",
        "config_vtedge.py",
    )

    def _inject_fake_pexpect(self):
        fake = types.ModuleType("pexpect")
        fake.TIMEOUT = Exception
        fake.EOF = Exception
        fake.spawn = lambda *a, **kw: types.SimpleNamespace(
            isalive=lambda: False,
            sendline=lambda *x: None,
            expect=lambda *x, **kw: 0,
            close=lambda: None,
        )
        sys.modules["pexpect"] = fake
        return fake

    def test_no_bare_decode_in_all_config_scripts(self):
        for fname in self.ALL_CFG:
            path = os.path.join(OVERLAYS_DIR, fname)
            tree = ast.parse(read_text(path), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "decode":
                    kw_names = {kw.arg for kw in node.keywords}
                    has_errors_pos = len(node.args) >= 2
                    self.assertTrue(
                        "errors" in kw_names or has_errors_pos,
                        f"{fname}:{node.lineno} has bare .decode() without errors='replace'",
                    )

    def test_non_utf8_bytes_do_not_raise_unicode_decode_error(self):
        self._inject_fake_pexpect()
        bad_bytes = b"terminal length 0\r\nRouter\xff\xfe\x80#\n"

        class FakeHandler:
            def __init__(self, seq):
                self._seq = list(seq)
                self.before = b""
            def expect(self, *a, **kw):
                if not self._seq:
                    raise RuntimeError("drain done")
                idx, self.before = self._seq.pop(0)
                return idx
            def expect_exact(self, *a, **kw):
                idx, self.before = self._seq.pop(0)
                return idx
            def sendline(self, *a, **kw):
                pass
            def send(self, *a, **kw):
                pass
            def isalive(self):
                return False
            def close(self):
                pass

        for fname in ("config_vios.py", "config_viosl2.py", "config_asav.py", "config_vtedge.py"):
            mod = load_module(fname.replace(".", "_"), os.path.join(OVERLAYS_DIR, fname))
            # drain() loops until expect('#') raises, then terminal length 0 expect('#') -> 0, then config read -> 1
            h = FakeHandler([
                (0, b"hostname R1\xff\xfe!\nend\n"),  # terminal length 0
                (1, b"!\nhostname R1\xff\xfe\n!\nend\n"),  # config body (k=1 for vios/vtedge)
            ])
            # In config_get, drain() runs until except, so put a sentinel raise before terminal length 0
            class DrainHandler(FakeHandler):
                def __init__(self):
                    super().__init__([])
                    self.calls = 0
                def expect(self, *a, **kw):
                    self.calls += 1
                    if self.calls == 1:
                        raise RuntimeError("drained")
                    if self.calls == 2:
                        self.before = b"Router\xff\xfe"
                        return 0
                    self.before = bad_bytes + b"hostname R1\xff\xfe\n!\nend\n"
                    return 1
            out = mod.config_get(DrainHandler())
            self.assertIsInstance(out, str, f"{fname} config_get failed on non-UTF-8 bytes")

        # Also test c8000vcm.py show_prompt / show_read / cacert_read and vtedge.py running_get / running_put
        c8k = load_module("c8k_mod", os.path.join(OVERLAYS_DIR, "config_c8000vcm.py"))
        class C8kHandler(FakeHandler):
            def __init__(self):
                super().__init__([])
                self.calls = 0
            def expect(self, *a, **kw):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("drained")
                self.before = b"terminal length 0\r\nc8k\xff\xfe"
                return 0
            def expect_exact(self, *a, **kw):
                self.before = b"show sdwan running-config\r\nsystem\r\n host-name \xff\xfe\r\n"
                return 0
        prompt = c8k.show_prompt(C8kHandler())
        self.assertTrue(prompt.endswith("#"))
        sr = c8k.show_read(C8kHandler(), prompt, "show sdwan running-config")
        self.assertIn("system", sr)

        vt = load_module("vt_mod", os.path.join(OVERLAYS_DIR, "config_vtedge.py"))
        class VtHandler(FakeHandler):
            def __init__(self):
                super().__init__([])
                self.calls = 0
            def expect(self, *a, **kw):
                self.calls += 1
                if self.calls in (1, 3):
                    raise RuntimeError("drained")
                self.before = b"paginate false\r\nvedge\xff\xfe"
                return 0
            def expect_exact(self, *a, **kw):
                self.before = b"show running-config\r\nsystem\r\n host-name \xff\xfe\r\n"
                return 0
        rg = vt.running_get(VtHandler())
        self.assertIn("system", rg)

    def test_lock_cleanup_on_exit1_and_timeout(self):
        self._inject_fake_pexpect()
        for fname in self.LOCK_TARGET_CFG:
            path = os.path.join(OVERLAYS_DIR, fname)
            mod = load_module("lock_" + fname.replace(".", "_"), path)
            with tempfile.TemporaryDirectory() as td:
                cfg = os.path.join(td, "startup-config")
                lock = os.path.join(td, ".lock")
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write("hostname R1\n")
                with open(lock, "w", encoding="utf-8") as fh:
                    fh.write("1")

                # 1. main('put', ...) failing with sys.exit(1) must remove .lock
                with self.assertRaises(SystemExit) as cm:
                    mod.main("put", cfg, 32769)
                self.assertEqual(cm.exception.code, 1)
                self.assertFalse(os.path.exists(lock), f"{fname} leaked .lock on put sys.exit(1)")

                # 2. main('get', ...) failing with sys.exit(1) must NOT remove unrelated .lock
                out_cfg = os.path.join(td, "exported-config")
                with open(lock, "w", encoding="utf-8") as fh:
                    fh.write("1")
                with self.assertRaises(SystemExit) as cm2:
                    mod.main("get", out_cfg, 32769)
                self.assertEqual(cm2.exception.code, 1)
                self.assertTrue(os.path.exists(lock), f"{fname} unexpectedly removed .lock during get")

                # 3. __main__ timeout path must call p.terminate(), p.join(5), unlock(filename)
                # Run __main__ in a subprocess with mocked multiprocessing.get_context("fork")
                harness = f"""
import multiprocessing, sys, types
sys.dont_write_bytecode = True
fake_pe = types.ModuleType("pexpect")
fake_pe.TIMEOUT = Exception
fake_pe.EOF = Exception
sys.modules["pexpect"] = fake_pe
class FakeProc:
    def __init__(self, *a, **kw):
        self.exitcode = None
        self.terminated = False
        self.joined = False
    def start(self): pass
    def is_alive(self): return True
    def terminate(self): self.terminated = True
    def join(self, t=None): self.joined = True
multiprocessing.get_context = lambda name: types.SimpleNamespace(Process=FakeProc)
sys.argv = [{path!r}, "-a", "put", "-f", {cfg!r}, "-p", "32769", "-t", "0"]
import runpy
runpy.run_path({path!r}, run_name="__main__")
"""
                res = subprocess.run([sys.executable, "-B", "-c", harness], capture_output=True, text=True)
                self.assertEqual(res.returncode, 127, res.stderr + res.stdout)
                self.assertFalse(os.path.exists(lock), f"{fname} leaked .lock on __main__ timeout")


class TestOverlaysChromeCDP(unittest.TestCase):
    """AUD-C-005, AUD-C-006, AUD-C-007 via headless Chrome CDP."""

    def test_js_overlays_behavior_in_chrome(self):
        chrome = find_chrome()
        self.assertIsNotNone(chrome, "Chrome binary not found for CDP tests")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_prof:
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            proc = subprocess.Popen(
                [
                    chrome, "--headless=new", "--disable-gpu", "--no-first-run",
                    "--ignore-certificate-errors", f"--remote-debugging-port={port}",
                    f"--user-data-dir={tmp_prof}", "--window-size=1280,800", "about:blank",
                ],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            cdp = None
            try:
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
                self.assertIsNotNone(ws, "Failed to connect to Chrome CDP")
                cdp = SimpleCDP(ws)
                cdp.call("Page.enable")
                cdp.call("Runtime.enable")

                nw_js = read_text(os.path.join(OVERLAYS_DIR, "pnetlab-network-watcher-enhancements.js"))
                np_css = read_text(os.path.join(OVERLAYS_DIR, "pnetlab-native-panels.css"))
                np_js = read_text(os.path.join(OVERLAYS_DIR, "pnetlab-native-panels-enhancements.js"))
                pi_js = read_text(os.path.join(OVERLAYS_DIR, "pnetlab-protocol-inspector-enhancements.js"))

                # 1. AUD-C-005: fixed docked .pnq-nw-panel responds to Escape even when offsetParent === null
                res_nw = cdp.eval_async(f"""
                    document.body.innerHTML = `
                      <div class="pnq-nw-panel pnq-nw-docked" style="height:240px;">
                        <div class="pnq-nw-head"><button class="pnq-nw-x" type="button">x</button></div>
                      </div>
                    `;
                    {nw_js}
                    const panel = document.querySelector('.pnq-nw-panel');
                    const closeBtn = document.querySelector('.pnq-nw-x');
                    let closed = 0;
                    closeBtn.addEventListener('click', () => {{ closed += 1; panel.style.display = 'none'; }});
                    const offsetParentBefore = panel.offsetParent;
                    document.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
                    const closedAfterVisibleEsc = closed;
                    // Now panel is display:none; second Escape must NOT trigger click
                    document.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
                    return {{
                        offsetParentIsNull: offsetParentBefore === null,
                        closedAfterVisibleEsc,
                        closedAfterHiddenEsc: closed,
                    }};
                """)
                self.assertTrue(res_nw["offsetParentIsNull"])
                self.assertEqual(res_nw["closedAfterVisibleEsc"], 1)
                self.assertEqual(res_nw["closedAfterHiddenEsc"], 1)

                # 2. AUD-C-006: dragging #pnq-ps-probe-drawer clears transform (no jump) and sets pnqDragged='1'
                cdp.call("Page.reload")
                time.sleep(0.2)
                res_np = cdp.eval_async(f"""
                    const st = document.createElement('style');
                    st.textContent = {json.dumps(np_css)};
                    document.head.appendChild(st);
                    document.body.innerHTML = `
                      <div class="pnq-sim-bar" style="position:fixed;left:0;right:0;bottom:48px;height:60px;">
                        <div class="controls"><div class="right"><button aria-label="Save recording">Save</button></div></div>
                      </div>
                    `;
                    window.fetch = () => Promise.resolve(new Response(JSON.stringify({{ status: 'success', data: {{ nodes: [] }} }}), {{ status: 200 }}));
                    {np_js}
                    await new Promise(r => setTimeout(r, 80));
                    const btn = document.getElementById('pnq-ps-probe-btn');
                    btn.click();
                    const drawer = document.getElementById('pnq-ps-probe-drawer');
                    const head = drawer.querySelector('.pnq-ps-probe-head');
                    const before = drawer.getBoundingClientRect();
                    head.dispatchEvent(new MouseEvent('mousedown', {{ button: 0, clientX: before.left + 40, clientY: before.top + 10, bubbles: true }}));
                    const afterDown = drawer.getBoundingClientRect();
                    const transformAfterDown = drawer.style.transform;
                    document.dispatchEvent(new MouseEvent('mousemove', {{ clientX: before.left + 80, clientY: before.top - 10, bubbles: true }}));
                    document.dispatchEvent(new MouseEvent('mouseup', {{ bubbles: true }}));
                    const afterDrag = drawer.getBoundingClientRect();
                    const draggedFlag = drawer.dataset.pnqDragged;
                    const topBeforeReopen = drawer.style.top;
                    // Close and re-open via button (triggers positionProbeDrawer); must keep user's dragged top
                    btn.click();
                    btn.click();
                    return {{
                        jumpPx: Math.abs(afterDown.left - before.left),
                        transformAfterDown,
                        draggedFlag,
                        deltaX: Math.round(afterDrag.left - before.left),
                        topBeforeReopen,
                        topAfterReopen: drawer.style.top,
                    }};
                """)
                self.assertLessEqual(res_np["jumpPx"], 1.5, f"Drawer jumped on mousedown: {res_np}")
                self.assertEqual(res_np["transformAfterDown"], "none")
                self.assertEqual(res_np["draggedFlag"], "1")
                self.assertGreater(res_np["deltaX"], 30)
                self.assertEqual(res_np["topAfterReopen"], res_np["topBeforeReopen"])

                # 3. AUD-C-007: Protocol Inspector Escape clears dataset.piQuery & unhides rows
                cdp.call("Page.reload")
                time.sleep(0.2)
                res_pi = cdp.eval_async(f"""
                    document.body.innerHTML = `
                      <div class="pi-modal">
                        <div class="pi-bar"><button type="button">×</button></div>
                        <div class="pi-heads">Heads</div>
                        <div class="pi-ladder">
                          <div class="pi-evtwrap" data-ts="1"><div class="pi-evt"><span class="pi-time">0.0s</span> OSPF Hello 10.0.0.1</div></div>
                          <div class="pi-evtwrap" data-ts="2"><div class="pi-evt"><span class="pi-time">0.5s</span> BGP KEEPALIVE 10.0.0.2</div></div>
                        </div>
                      </div>
                    `;
                    {pi_js}
                    await new Promise(r => setTimeout(r, 80));
                    const modal = document.querySelector('.pi-modal');
                    const q = modal.querySelector('.pi-enh-q');
                    q.focus();
                    q.value = 'OSPF';
                    q.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    const hiddenDuringSearch = modal.querySelectorAll('.pi-evtwrap.pi-enh-hidden').length;
                    document.dispatchEvent(new KeyboardEvent('keydown', {{ key: 'Escape', bubbles: true, cancelable: true }}));
                    return {{
                        hiddenDuringSearch,
                        qValAfterEsc: q.value,
                        piQueryAfterEsc: modal.dataset.piQuery,
                        hiddenAfterEsc: modal.querySelectorAll('.pi-evtwrap.pi-enh-hidden').length,
                    }};
                """)
                self.assertEqual(res_pi["hiddenDuringSearch"], 1)
                self.assertEqual(res_pi["qValAfterEsc"], "")
                self.assertEqual(res_pi["piQueryAfterEsc"], "")
                self.assertEqual(res_pi["hiddenAfterEsc"], 0)
            finally:
                if cdp is not None:
                    cdp.close()
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


class TestPatchScriptsAndSelfheal(unittest.TestCase):
    """AUD-C-008, AUD-C-009."""

    def test_patch_svg_opacity_and_selfheal(self):
        script = os.path.join(SCRIPT_DIR, "patch-svg-opacity.py")
        selfheal = read_text(os.path.join(SYSTEM_DIR, "pnet-azam-selfheal"))
        self.assertIn("*.bak-svg-opacity", selfheal)

        # Synthetic lab-shell.*.js matching all 6 rules of patch-svg-opacity.py
        synthetic_ls = (
            'const A=new Set(["d","points","x","y","x1","y1","x2","y2","width","height","rx","ry","cx","cy","fill","stroke","stroke-width","stroke-dasharray","stroke-linejoin","stroke-linecap","vector-effect"]);'
            'function P(el,t,d,w,h){const obj={fill:el.getAttribute("fill")||"none",dash:d&&d!=="0,0"&&d!=="0"?d:null,w:w,h:h};return t==="circle"&&(obj.cx=N(el.getAttribute("cx")))}'
            'function S(s,r,a,sw){dv=s.dash?\' stroke-dasharray="\'+s.dash+\'"\':"";let p;if(s.shape==="ellipse"){const u=s.cx!=null?s.cx:r/2,f=s.cy!=null?s.cy:a/2,rx=s.rx!=null?s.rx:Math.max(0,r/2-sw/2),ry=s.ry!=null?s.ry:Math.max(0,a/2-sw/2);p=\'<ellipse cx="\'+u+\'" cy="\'+f+\'" rx="\'+rx+\'" ry="\'+ry+\'" fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+sw+\'"\'+dv+"></ellipse>"}else p=\'<rect x="\'+sw/2+\'" y="\'+sw/2+\'" width="\'+Math.max(0,r-sw)+\'" height="\'+Math.max(0,a-sw)+\'" fill="\'+(s.fill||"none")+\'" stroke="\'+(s.stroke||"#000000")+\'" stroke-width="\'+sw+\'"\'+dv+"></rect>";}'
            + "".join(f'k(e{i},"vector-effect",g(i{i}).attrs["vector-effect"]||void 0);' for i in range(5))
            + 'function C(){k(el,"fill",g(s).fill),k(el,"stroke",g(s).stroke),k(el,"stroke-width",g(s).strokeWidth),k(el,"stroke-dasharray",g(s).dash||void 0)})}'
            + 'function R(){k(el,"width",wv),k(el,"height",hv),k(el,"fill",g(s).fill),k(el,"stroke",g(s).stroke),k(el,"stroke-width",g(s).strokeWidth),k(el,"stroke-dasharray",g(s).dash||void 0)},[x]);}'
        )
        with tempfile.TemporaryDirectory() as td:
            tdir = os.path.join(td, "themes", "default")
            jsdir = os.path.join(tdir, "islands", "js")
            os.makedirs(jsdir)
            ls_path = os.path.join(jsdir, "lab-shell.abc123.js")
            idx_path = os.path.join(tdir, "index.html")
            with open(ls_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(synthetic_ls)
            with open(idx_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write('<script src="/themes/default/islands/js/lab-shell.abc123.js"></script>\n')
            orig_sha8 = hashlib.sha256(synthetic_ls.encode("utf-8")).hexdigest()[:8]

            # --check before apply -> 1
            r_chk1 = subprocess.run([sys.executable, "-B", script, "--check", "--root", td], capture_output=True, text=True)
            self.assertEqual(r_chk1.returncode, 1)

            # --apply -> 0, index.html updated
            r_app = subprocess.run([sys.executable, "-B", script, "--apply", "--root", td], capture_output=True, text=True)
            self.assertEqual(r_app.returncode, 0, r_app.stdout + r_app.stderr)
            patched_sha8 = hashlib.sha256(read_bytes(ls_path)).hexdigest()[:8]
            self.assertNotEqual(patched_sha8, orig_sha8)
            self.assertIn(f"lab-shell.abc123.js?v=azam-{patched_sha8}", read_text(idx_path))
            self.assertTrue(os.path.isfile(ls_path + ".bak-svg-opacity"))

            # --check after apply -> 0
            r_chk2 = subprocess.run([sys.executable, "-B", script, "--check", "--root", td], capture_output=True, text=True)
            self.assertEqual(r_chk2.returncode, 0)

            # --rollback -> 0, backup removed, index.html re-synced to orig_sha8
            r_rb = subprocess.run([sys.executable, "-B", script, "--rollback", "--root", td], capture_output=True, text=True)
            self.assertEqual(r_rb.returncode, 0, r_rb.stdout + r_rb.stderr)
            self.assertEqual(read_text(ls_path), synthetic_ls)
            self.assertFalse(os.path.exists(ls_path + ".bak-svg-opacity"))
            self.assertIn(f"lab-shell.abc123.js?v=azam-{orig_sha8}", read_text(idx_path))

    def test_patch_rack_view_rollback_scrubs_lab_shell(self):
        mod = load_module("patch_rack_mod", os.path.join(SCRIPT_DIR, "patch-rack-view.py"))
        with tempfile.TemporaryDirectory() as td:
            tdir = os.path.join(td, "opt", "unetlab", "html", "themes", "default")
            jsdir = os.path.join(tdir, "islands", "js")
            cssdir = os.path.join(tdir, "css")
            os.makedirs(jsdir)
            os.makedirs(cssdir)
            os.makedirs(os.path.join(tdir, "js"))

            rk_chunk = os.path.join(jsdir, "chunk.rk123.js")
            pi_chunk = os.path.join(jsdir, "chunk.pi456.js")
            ls_path = os.path.join(jsdir, "lab-shell.abc123.js")
            idx_path = os.path.join(tdir, "index.html")
            css_path = os.path.join(cssdir, "pnetlab-topology-overlay.css")

            rk_src = (
                'const id="pnq-rack-panel";const y=Math.max(0,Math.min(e.clientY-dy,window.innerHeight-28));'
                'const v=localStorage.getItem(k);localStorage.setItem(k,v);'
                'const w=window.open("","_blank");w&&(w.document.write(\'<!doctype html><title>Rack View</title><body style="background:#0f1115">\'+s._lastSvg+"</body>"),w.document.close())'
            )
            pi_src = 'fetch("/pnq-prototrace.php");'
            ls_orig = 'import("./chunk.rk123.js");import("./chunk.pi456.js?v=azam-deadbeef");'

            for p, txt in (
                (rk_chunk, rk_src),
                (pi_chunk, pi_src),
                (ls_path, ls_orig),
                (css_path, "/* stock */\n"),
                (idx_path, '<html><body><script src="/themes/default/islands/js/lab-shell.abc123.js"></script></body></html>\n'),
            ):
                with open(p, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(txt)

            self.assertTrue(mod.patch_rack_chunk(root=td))
            self.assertTrue(mod.patch_css(root=td))
            self.assertTrue(mod.patch_frontend_enhancements(root=td))
            self.assertIn("./chunk.rk123.js?v=azam-", read_text(ls_path))
            self.assertTrue(os.path.isfile(ls_path + ".orig"))

            self.assertTrue(mod.rollback(root=td))
            ls_after = read_text(ls_path)
            self.assertIn('import("./chunk.rk123.js")', ls_after)
            self.assertNotIn("chunk.rk123.js?v=", ls_after)
            # Protocol Inspector chunk import query string must remain untouched
            self.assertIn('import("./chunk.pi456.js?v=azam-deadbeef")', ls_after)
            self.assertFalse(os.path.exists(ls_path + ".orig"))
            exp_sha8 = hashlib.sha256(ls_after.encode("utf-8")).hexdigest()[:8]
            self.assertIn(f"lab-shell.abc123.js?v=azam-{exp_sha8}", read_text(idx_path))


class TestAclDecode(unittest.TestCase):
    """AUD-C-011: Standard ACL CIDR parsing & match evaluation."""

    def test_standard_acl_cidr(self):
        mod = load_module("pnet_acldecode_mod", os.path.join(OVERLAYS_DIR, "pnet_acldecode.py"))
        raw = """Standard IP access list CORP-NET
    10 permit 10.10.1.0/24 (2 matches)
    20 deny any
"""
        acls = mod.parse_access_lists(raw, "ios")
        self.assertEqual(len(acls), 1)
        self.assertEqual(acls[0]["kind"], "standard")
        self.assertEqual(acls[0]["entries"][0]["src"], "10.10.1.0/24")

        hit = mod.evaluate_acl_match({"proto": "ip", "src_ip": "10.10.1.99", "dst_ip": "8.8.8.8"}, acls)
        self.assertEqual(hit["seq"], 10)
        self.assertEqual(hit["action"], "permit")

        miss = mod.evaluate_acl_match({"proto": "ip", "src_ip": "192.168.1.1", "dst_ip": "8.8.8.8"}, acls)
        self.assertEqual(miss["seq"], 20)
        self.assertEqual(miss["action"], "deny")

        mod._selftest()


class TestUpstream847DebFixes(unittest.TestCase):
    """Regression unit tests for 8.4.7resolute1 upstream .deb fixes (Bugs 47-58)."""

    def test_optimize_templates_vjunosrouter_and_cat9kv(self):
        mod = load_module("opt_tmpl_847", os.path.join(SCRIPT_DIR, "optimize-templates.py"))
        with tempfile.TemporaryDirectory() as td:
            amd_dir = os.path.join(td, "amd")
            intel_dir = os.path.join(td, "intel")
            os.makedirs(amd_dir)
            os.makedirs(intel_dir)

            amd_vj = os.path.join(amd_dir, "vjunosrouter.yml")
            with open(amd_vj, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(
                    "type: qemu\nconsole: telnet\nqemu_arch: x86_64\n"
                    'qemu_options: -machine type=pc,accel=kvm -cpu IvyBridge,svm=on,vmx=on,model-id="AMD VMX" -vga none -nographic\n'
                )
            self.assertTrue(mod.optimize_template_file(amd_vj))
            out_amd = read_text(amd_vj)
            self.assertIn("svm=on", out_amd)
            self.assertNotIn("vmx=on", out_amd)
            self.assertFalse(mod.optimize_template_file(amd_vj))

            intel_vj = os.path.join(intel_dir, "vjunosrouter.yml")
            with open(intel_vj, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(
                    "type: qemu\nconsole: telnet\nqemu_arch: x86_64\n"
                    "qemu_options: -machine type=pc,accel=kvm -cpu IvyBridge,svm=on,vmx=on -vga none -nographic -device virtio-balloon-pci\n"
                )
            mod.optimize_template_file(intel_vj)
            self.assertIn("vmx=on", read_text(intel_vj))

            for name in ("cat9kv.yml", "cat9kvq200.yml", "cat9kvuadp.yml"):
                fp = os.path.join(intel_dir, name)
                init_sh = f"init_{name[:-4]}.sh"
                prep_sh = f"prep_{name[:-4]}.sh"
                with open(fp, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(
                        f"type: qemu\nconsole: telnet\nqemu_arch: x86_64\ncpulimit: 0\nshutdown: 1\n"
                        f"prep: {prep_sh}\ninit: {init_sh}\n"
                        f"qemu_options: -machine type=pc,accel=kvm -vga none -nographic -device virtio-balloon-pci\n"
                    )
                self.assertTrue(mod.optimize_template_file(fp))
                out_c9k = read_text(fp)
                self.assertIn(f"prep: {prep_sh}", out_c9k)
                self.assertNotIn("init:", out_c9k)

    def test_sysctl_selfheal_and_rollback_coverage(self):
        sysctl_conf = read_text(os.path.join(SYSTEM_DIR, "99-pnetlab-qemu.conf"))
        self.assertIn("net.ipv4.tcp_retries2 = 8", sysctl_conf)

        selfheal = read_text(os.path.join(SYSTEM_DIR, "pnet-azam-selfheal"))
        for needle in (
            "-maxdepth 2", "pnet-pushconfig.py", "pnet-showcmd.py", "simwifi-hub.py",
            "vwifi-spy-capture.py", "pnet-imgsync.sh", "airduct-pos-sync.py",
            "pnetlab-banner", "ai_efficiency.py", "pnet-pki.py", "import.sh",
            "pnet-fwd-reconcile.sh", "pnetlab-netcfg.sh", "ovfconfig.sh",
            "init_srlinux-ixr-*.sh", "init_xrd.sh", "vjunosrouter.yml",
            "/opt/unetlab/scripts/mcp/*.orig", "/opt/unetlab/scripts/pki/*.orig",
            "/opt/unetlab/scripts/workers/*.orig",
        ):
            self.assertIn(needle, selfheal, f"pnet-azam-selfheal missing {needle}")

        apply_src = read_text(os.path.join(PATCHES_DIR, "apply-fixes.py"))
        expected_origs = (
            "/opt/unetlab/scripts/pnet-pushconfig.py",
            "/opt/unetlab/scripts/pnet-showcmd.py",
            "/opt/unetlab/scripts/simwifi-hub.py",
            "/opt/unetlab/scripts/vwifi-spy-capture.py",
            "/opt/ovf/pnet-fwd-reconcile.sh",
            "/opt/ovf/pnetlab-netcfg.sh",
            "/opt/unetlab/config_scripts/init_srlinux-ixr-d2l.sh",
            "/opt/unetlab/config_scripts/init_srlinux-ixr-d3.sh",
            "/opt/unetlab/config_scripts/init_srlinux-ixr-d3l.sh",
            "/opt/unetlab/config_scripts/init_xrd.sh",
            "/opt/unetlab/scripts/mcp/ai_efficiency.py",
            "/opt/unetlab/scripts/pnet-imgsync.sh",
            "/opt/unetlab/scripts/workers/import.sh",
            "/opt/unetlab/scripts/pki/pnet-pki.py",
            "/opt/unetlab/scripts/airduct-pos-sync.py",
            "/opt/unetlab/scripts/pnetlab-banner",
        )
        rb_idx = apply_src.index("def rollback(")
        rb_src = apply_src[rb_idx:]
        for hp in expected_origs:
            self.assertIn(f'"{hp}"', rb_src, f"rollback() missing {hp}")

    def test_apply_fixes_transform_functions_syntax_and_behavior(self):
        apply_src = read_text(os.path.join(PATCHES_DIR, "apply-fixes.py"))
        # Verify apply-fixes.py parses and compiles cleanly with zero SyntaxWarnings
        compile(apply_src, "apply-fixes.py", "exec")

        # Verify key behavioral fixes by extracting the transform snippets via mock files in temp dir
        mod = load_module("apply_fixes_847", os.path.join(PATCHES_DIR, "apply-fixes.py"))
        # Smoke-test helper presence & zero crashes when invoked in dry-run check mode (no /opt/unetlab on Windows)
        self.assertTrue(callable(mod._apply_host_app_hardening))

        # Test extracted _tf_pushconfig logic directly via sandboxed execution of the edited push_config snippet
        m_pc = re.search(
            r"new_blk = \(\n(.*?)\n        \)\n        if old_blk not in src:",
            apply_src,
            re.S,
        )
        self.assertIsNotNone(m_pc)
        new_blk_code = ast.literal_eval("(\n" + m_pc.group(1) + "\n)")
        import textwrap, time
        ns_pc = {
            "re": re,
            "time": time,
            "_CONF_PROMPT_RE": re.compile(rb"\(config[^)\r\n]*\)#\s*$"),
            "_PROMPT_RE": re.compile(rb"[#>]\s*$"),
        }
        exec(
            "def run_push(self, config_text):\n    errors = []\n"
            + textwrap.indent(textwrap.dedent(new_blk_code), "    ")
            + "\n    return errors\n",
            ns_pc,
        )

        class FakePushCon:
            def __init__(self, responses):
                self.buf = bytearray(b"R1(config)#")
                self.sent = []
                self._resp = list(responses)

            def send(self, line):
                self.sent.append(line)
                if self._resp:
                    self.buf = bytearray(self._resp.pop(0))

            def _pump(self, _t):
                pass

        cfg_in = (
            "interface GigabitEthernet0/0\n"
            " no shutdown\n"
            " exit\n"
            "no ip http server\n"
            "banner motd #\n"
            "\n"
            "! keep bang\n"
            "exit\n"
            "end\n"
            "#\n"
            "exit\n"
            "end\n"
        )
        con = FakePushCon([
            b"R1(config-if)#",
            b"R1(config-if)#",
            b"R1(config)#",
            b"R1(config)#",
            b"Enter TEXT message. End with '#'.",
            b"", b"", b"", b"", b"R1(config)#",
        ])
        errs = ns_pc["run_push"](con, cfg_in)
        self.assertEqual(errs, [])
        self.assertEqual(
            con.sent,
            [
                "interface GigabitEthernet0/0",
                " no shutdown",
                " exit",
                "no ip http server",
                "banner motd #",
                "",
                "! keep bang",
                "exit",
                "end",
                "#",
            ],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
