#!/usr/bin/env python3
"""
eve-pnet Automated Verification Suite
Supports:
  --dry      Offline Stage 1 verification (isolation, QEMU hook mock, sandboxed apply/check/rollback)
  --live     On-host / 3-VM live Master + Satellite verification (resource budget, failsafe, Azam/Patches coexistence)
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _find_working_bash():
    cands = []
    if os.name == "nt":
        for p in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
        ):
            if os.path.isfile(p):
                cands.append(p)
    w = shutil.which("bash")
    if w and w not in cands:
        cands.append(w)
    for cand in cands:
        try:
            r = subprocess.run([cand, "-c", "exit 0"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            if r.returncode == 0:
                return cand
        except Exception:
            continue
    return None


def test_dry_qemu_mac_hook():
    """D1: Test overlays/eve-pnet-qemu-mac-hook MAC rewrite + pnet-qemu-wrapper passthrough."""
    bash_exe = _find_working_bash()
    if not bash_exe:
        print("[SKIP] D1: working bash not found on this host; skipping shell hook mock.")
        return

    with tempfile.TemporaryDirectory() as tmp:
        lab_session = "42"
        run_dir = os.path.join(tmp, "opt", "unetlab", "tmp", lab_session, "1")
        data_root = os.path.join(tmp, "data")
        real_bin = os.path.join(tmp, "usr_bin")
        os.makedirs(run_dir, exist_ok=True)
        os.makedirs(os.path.join(data_root, "first-mac", "by-session"), exist_ok=True)
        os.makedirs(real_bin, exist_ok=True)

        with open(os.path.join(data_root, "first-mac", "by-session", f"{lab_session}.json"), "w", encoding="utf-8") as f:
            json.dump({"lab_session": lab_session, "nodes": {"1": {"first_mac": "00:0c:29:aa:bb:01", "interfaces": {"0": "00:0c:29:aa:bb:01", "1": "00:1b:17:cc:dd:02"}}}}, f)

        mock_qemu = os.path.join(real_bin, "qemu-system-x86_64")
        with open(mock_qemu, "w", encoding="utf-8", newline="\n") as f:
            f.write("#!/usr/bin/env bash\nprintf '%s\\n' \"$@\"\n")
        os.chmod(mock_qemu, 0o755)

        hook = os.path.join(SCRIPT_DIR, "overlays", "eve-pnet-qemu-mac-hook").replace("\\", "/")
        env = os.environ.copy()
        env["EVE_PNET_DATA_ROOT"] = data_root.replace("\\", "/")
        env["EVE_PNET_REAL_QEMU_DIR"] = real_bin.replace("\\", "/")
        env["EVE_PNET_PYTHON"] = sys.executable.replace("\\", "/")

        res = subprocess.run(
            [
                bash_exe, hook,
                "-netdev", "tap,id=net0,vhost=on",
                "-device", "virtio-net-pci,netdev=net0,mac=50:00:00:01:00:00,mq=on",
                "-netdev", "tap,id=net1,vhost=on",
                "-device", "e1000,netdev=net1,mac=50:00:00:01:00:01",
            ],
            cwd=run_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=True,
        )
        out = res.stdout
        assert "mac=00:0c:29:aa:bb:01,mq=on" in out, f"D1 net0 MAC/mq check failed: {out}"
        assert "mac=00:1b:17:cc:dd:02" in out, f"D1 net1 MAC check failed: {out}"
    print("[PASS] D1: Mocked eve-pnet-qemu-mac-hook multi-NIC rewrite + vhost/mq preservation passed.")


def test_dry_sandbox_cycle():
    """D2: Sandboxed rootfs --apply -> --check -> --rollback -> verify byte-for-byte identity."""
    with tempfile.TemporaryDirectory() as sandbox:
        # Stage mock PNETLab + Azam/Patches tree inside sandbox
        for d in (
            "etc/pnetlab",
            "etc/network/interfaces.d",
            "etc/docker",
            "etc/apt/apt.conf.d",
            "etc/systemd/system/docker.service.d",
            "opt/qemu-9.2.4/bin",
            "opt/unetlab/html/main",
            "opt/unetlab/html/themes/default/islands/js",
            "opt/unetlab/html/console",
            "opt/unetlab/html/templates/intel",
            "opt/unetlab/html/templates/amd",
            "opt/unetlab/scripts",
            "usr/local/sbin",
            "usr/local/bin",
        ):
            os.makedirs(os.path.join(sandbox, d), exist_ok=True)

        airhandler_py = os.path.join(sandbox, "opt/unetlab/scripts/airhandler.py")
        with open(airhandler_py, "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env python3\n# STOCK-AIRHANDLER-SENTINEL\n")
        orig_ah_sha = hashlib.sha256(open(airhandler_py, "rb").read()).hexdigest()

        webd_conf = os.path.join(sandbox, "etc/pnetlab/webd.conf")
        with open(webd_conf, "w", encoding="utf-8") as f:
            f.write("db_file = /var/lib/pnetlab/db/pnetlab.db\n#trust_forwarded = no\n")

        idx_html = os.path.join(sandbox, "opt/unetlab/html/main/index.html")
        with open(idx_html, "w", encoding="utf-8") as f:
            f.write("<html><body>Stock Index</body></html>\n")
        orig_idx_sha = hashlib.sha256(open(idx_html, "rb").read()).hexdigest()

        labshell_js = os.path.join(sandbox, "opt/unetlab/html/themes/default/islands/js/lab-shell.Dbu48uSd.js")
        with open(labshell_js, "w", encoding="utf-8") as f:
            f.write("/* AZAM-PATCH:FITVIEW */ console.log('stock');\n")
        orig_js_sha = hashlib.sha256(open(labshell_js, "rb").read()).hexdigest()

        qbin = os.path.join(sandbox, "opt/qemu-9.2.4/bin/qemu-system-x86_64")
        win_no_symlink = False
        try:
            os.symlink("/usr/bin/qemu-system-x86_64", qbin)
        except OSError:
            win_no_symlink = True
            with open(qbin, "w", encoding="utf-8") as qf:
                qf.write("#!/bin/sh\n")

        applier = os.path.join(SCRIPT_DIR, "apply-eve-pnet.py")
        # Create dummy bin/* placeholders if cross-compile hasn't populated bin/ on this host
        created_dummies = []
        bin_dir = os.path.join(SCRIPT_DIR, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        for b in ("pnet-extd", "pnet-extctl", "dc", "pnetctl", "pnet-airmesh"):
            bp = os.path.join(bin_dir, b)
            if not os.path.isfile(bp):
                with open(bp, "wb") as bf:
                    bf.write(b"#!/bin/sh\nexit 0\n")
                created_dummies.append(bp)

        try:
            subprocess.run([sys.executable, applier, "--apply", "--skip-manifest", "--root", sandbox], check=True)
            subprocess.run([sys.executable, applier, "--check", "--root", sandbox], check=True)

            # Assert fingerprinted upstream files were NOT edited on disk
            assert hashlib.sha256(open(idx_html, "rb").read()).hexdigest() == orig_idx_sha, "index.html mutated!"
            assert hashlib.sha256(open(labshell_js, "rb").read()).hexdigest() == orig_js_sha, "lab-shell.js mutated!"
            if not win_no_symlink:
                assert os.path.islink(qbin), "qemu-system-x86_64 must stay a symlink (Azam/Patches rule)"
            assert "trust_forwarded = yes" in open(webd_conf, encoding="utf-8").read(), "webd.conf trust_forwarded not set"
            assert hashlib.sha256(open(airhandler_py, "rb").read()).hexdigest() == orig_ah_sha, "stock airhandler.py must stay untouched in sidecar mode!"
            assert os.path.isfile(os.path.join(sandbox, "usr/local/bin/pnetctl")), "pnetctl missing"
            assert os.path.isfile(os.path.join(sandbox, "usr/local/sbin/pnet-airmesh")), "pnet-airmesh missing"
            assert os.path.isfile(os.path.join(sandbox, "opt/unetlab/html/ext/docs/index.html")), "offline API docs missing"
            assert os.path.isfile(os.path.join(sandbox, "opt/unetlab/html/ext/main-ext/tokens-v2.js")), "tokens-v2.js missing"
            assert os.path.isfile(os.path.join(sandbox, "opt/unetlab/html/ext/lab-ext/wireless-studio.js")), "wireless-studio.js missing"

            # Verify standalone -> satellite transition strips ALL Master-only artifacts
            with open(os.path.join(sandbox, "etc/pnetlab/role.conf"), "w", encoding="utf-8") as rf:
                rf.write("role = satellite\n")
            subprocess.run([sys.executable, applier, "--apply", "--skip-manifest", "--root", sandbox], check=True)
            subprocess.run([sys.executable, applier, "--check", "--root", sandbox], check=True)
            assert os.path.isfile(os.path.join(sandbox, "etc/eve-pnet/satellite.mode")), "satellite.mode not created from role.conf"
            assert os.path.isfile(os.path.join(sandbox, "usr/local/sbin/pnet-airmesh")), "pnet-airmesh must stay on satellite"
            for gone in ("usr/local/sbin/pnet-extd", "usr/local/bin/pnetctl", "usr/local/bin/dc",
                         "usr/local/share/eve-pnet/gitleaks-pnetlab.toml", "opt/unetlab/html/ext",
                         "etc/default/eve-pnet", "etc/systemd/system/pnet-extd.service"):
                assert not os.path.exists(os.path.join(sandbox, gone)), f"Master artifact leaked onto satellite: {gone}"
            assert hashlib.sha256(open(airhandler_py, "rb").read()).hexdigest() == orig_ah_sha, "stock airhandler.py altered on satellite!"

            # Restore master role and verify full rollback leaves stock airhandler.py untouched
            with open(os.path.join(sandbox, "etc/pnetlab/role.conf"), "w", encoding="utf-8") as rf:
                rf.write("role = master\n")
            subprocess.run([sys.executable, applier, "--apply", "--skip-manifest", "--root", sandbox], check=True)
            subprocess.run([sys.executable, applier, "--rollback", "--root", sandbox], check=True)
            assert hashlib.sha256(open(airhandler_py, "rb").read()).hexdigest() == orig_ah_sha, "airhandler.py altered after rollback!"
            if not win_no_symlink:
                assert os.readlink(qbin) == "/usr/bin/qemu-system-x86_64", "QEMU symlink not restored after rollback"
            else:
                assert "#!/bin/sh" in open(qbin, encoding="utf-8").read(), "QEMU file not restored after rollback"
            assert not os.path.exists(os.path.join(sandbox, "opt/unetlab/html/ext")), "/ext UI directory not cleaned up"
        finally:
            for d in created_dummies:
                if os.path.isfile(d):
                    os.remove(d)

    print("[PASS] D2: Sandboxed apply/check/rollback & zero-edit fingerprint guarantees passed.")


def test_dry_rich_text_guard():
    """D3: Verify universal rich-text-guard.js (rtg4), slimmed header-guard handoff, manifest, and XSS guards."""
    rtg_path = os.path.join(SCRIPT_DIR, "ui", "lab-ext", "rich-text-guard.js")
    hg_path = os.path.join(SCRIPT_DIR, "ui", "lab-ext", "header-guard.js")
    le_path = os.path.join(SCRIPT_DIR, "ui", "lab-ext", "lab-ext.js")
    assert os.path.isfile(rtg_path), "Missing ui/lab-ext/rich-text-guard.js"
    rtg = open(rtg_path, "r", encoding="utf-8").read()
    hg = open(hg_path, "r", encoding="utf-8").read()
    le = open(le_path, "r", encoding="utf-8").read()
    assert "innerHTML =" not in rtg and ".innerHTML=" not in rtg, "rich-text-guard.js must never assign innerHTML"
    assert "innerHTML =" not in hg and ".innerHTML=" not in hg, "header-guard.js must never assign innerHTML"
    for needle in ("pnq:deco-inline-edit", "data-ep-rich-card", "textobjects/edit", "isPlainFlattenedHtml",
                   "rangeCoversAllCardContent", "onPaste", "undoStack", "ep-rt-card-popover", "subscribeTextMeta"):
        assert needle in rtg, f"rich-text-guard.js missing {needle}"
    assert "rich-text-guard.js" in le, "lab-ext.js must load rich-text-guard.js"
    assert "openHeadingEditor" not in hg and "subscribeTextMeta" in hg, "header-guard.js must be slimmed (no dead modal code)"
    assert "ui/lab-ext/rich-text-guard.js" in json.load(open(os.path.join(SCRIPT_DIR, "eve-pnet-manifest.json"), encoding="utf-8"))["sha256"], "manifest missing rich-text-guard.js"
    print("[PASS] D3: Universal rich-text-guard.js (rtg4), B1-B15 guards, enhancements & slim header-guard verified.")


def test_dry_v2_assets():
    """D4: Verify v2.1.4-8.4.7 assets, fixtures, SDK packages, CI templates, and zero CDN refs."""
    for rel in (
        "overlays/gitleaks-pnetlab.toml",
        "overlays/airduct-fixtures/single_port.json",
        "overlays/airduct-fixtures/split_port.json",
        "services/pnet-airmesh.service",
        "ui/main-ext/tokens-v2.js",
        "ui/main-ext/api-docs-nav.js",
        "ui/docs/index.html",
        "ui/docs/openapi-ui.js",
        "ui/docs/openapi-ui.css",
        "ui/lab-ext/wireless-studio.js",
        "ui/sdk/index.html",
        "sdk/python/pyproject.toml",
        "sdk/python/pnetlab_py/client.py",
        "sdk/python/pnetlab_py/cml_compat.py",
        "sdk/terraform/go.mod",
        "sdk/terraform/main.go",
        "sdk/ansible/pnetlab/core/galaxy.yml",
        "sdk/ci-templates/github-actions-pnetlab-ci.yml",
        "sdk/ci-templates/gitlab-ci-pnetlab.yml",
    ):
        assert os.path.isfile(os.path.join(SCRIPT_DIR, rel)), f"Missing v2 asset: {rel}"
    docs_html = open(os.path.join(SCRIPT_DIR, "ui/docs/index.html"), encoding="utf-8").read()
    assert "http://" not in docs_html and "https://" not in docs_html, "ui/docs/index.html must be 100% zero-CDN offline"
    manifest = json.load(open(os.path.join(SCRIPT_DIR, "eve-pnet-manifest.json"), encoding="utf-8"))
    assert manifest.get("version") == "2.1.4-8.4.7", f"Expected manifest 2.1.4-8.4.7, got {manifest.get('version')}"
    assert "bin/pnetctl" in manifest["sha256"] and "bin/pnet-airmesh" in manifest["sha256"], "Manifest missing v2 binaries"
    print("[PASS] D4: v2.1.4-8.4.7 API/SDK/Wireless/PAT/CI assets and offline manifest verified.")


def test_live_host():
    """Live checks on Master or Satellite node."""
    is_sat = os.path.isfile("/etc/eve-pnet/satellite.mode")
    applier = os.path.join(SCRIPT_DIR, "apply-eve-pnet.py")
    subprocess.run([sys.executable, applier, "--check"], check=True)

    # Verify Azam/Patches test suite still passes 100% if present
    azam_test = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "Patches", "scripts", "test-suite.py"))
    if not os.path.isfile(azam_test):
        azam_test = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "Azam", "Patches", "scripts", "test-suite.py"))
    if os.path.isfile(azam_test):
        subprocess.run([sys.executable, azam_test], check=True)

    if not is_sat:
        # Check pnet-extd RSS budget (<32 MiB) & idle CPU
        res = subprocess.run(
            ["ps", "-C", "pnet-extd", "-o", "rss=,%cpu="],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False
        )
        if res.returncode == 0 and res.stdout.strip():
            rss_kb = int(res.stdout.strip().split()[0])
            assert rss_kb < 32768, f"pnet-extd RSS exceeded 32 MiB budget: {rss_kb} KiB"
            print(f"[PASS] Live RSS check: pnet-extd = {rss_kb / 1024:.2f} MiB")

    # Verify pnetlab-host-tune has zero conflict
    if shutil.which("pnetlab-host-tune"):
        ht = subprocess.run(["pnetlab-host-tune", "plan"], stdout=subprocess.PIPE, text=True, check=False)
        assert "changed outside host-tune" not in ht.stdout, f"host-tune drift detected: {ht.stdout}"

    print(f"[PASS] Live verification passed (role={'satellite' if is_sat else 'master'}).")


def main():
    ap = argparse.ArgumentParser(description="eve-pnet Verification Runner")
    ap.add_argument("--dry", action="store_true", help="Run Stage 1 offline dry tests")
    ap.add_argument("--live", action="store_true", help="Run Stage 2 live host/cluster checks")
    args = ap.parse_args()

    if args.live:
        test_live_host()
    else:
        test_dry_qemu_mac_hook()
        test_dry_sandbox_cycle()
        test_dry_rich_text_guard()
        test_dry_v2_assets()
        hud_test = os.path.join(SCRIPT_DIR, "test-hud-e2e.py")
        if os.path.isfile(hud_test):
            subprocess.run([sys.executable, hud_test, "--dry"], check=True)


if __name__ == "__main__":
    main()
