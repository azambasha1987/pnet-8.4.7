#!/usr/bin/env python3
"""patch-zero-blur-ui.py — Verify/apply/rollback zero-blur CSS overrides & idle-JS polling guards.

Delegates skin/zero-blur CSS deployment to Azam/Customization/scripts/install-azam-skins.py
(no binary or fragile 469 KB enhance-v2.css edits) and checks document.hidden guards on
eve-pnet UI pollers.

Usage:
  python3 Azam/Patches/scripts/patch-zero-blur-ui.py --check
  python3 Azam/Patches/scripts/patch-zero-blur-ui.py --apply [--default-skin obsidian-linear]
"""
import argparse, os, subprocess, sys

ROOT_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
INSTALL_SKINS = os.path.join(ROOT_REPO, "Azam", "Customization", "scripts", "install-azam-skins.py")
CSS_LIVE = "/opt/unetlab/html/assets-common/css/pnetlab-azam-skins.css"
POLLER_FILES = [
    "/opt/unetlab/html/ext/lab-ext/link-hover.js",
    "/opt/unetlab/html/ext/lab-ext/bpf-builder.js",
    "/opt/unetlab/html/ext/lab-ext/logicalmap.js",
]

def check():
    ok = True
    if os.path.isfile(CSS_LIVE):
        txt = open(CSS_LIVE, encoding="utf-8", errors="replace").read()
        if "backdrop-filter: none !important;" in txt and "obsidian-linear" in txt:
            print("[OK] Zero-blur CSS override + Obsidian Linear skin active")
        else:
            print("[FAIL] Zero-blur CSS override missing from", CSS_LIVE)
            ok = False
    else:
        print("[SKIP] Not on Linux PNetLab host:", CSS_LIVE)
    for pf in POLLER_FILES:
        if os.path.isfile(pf):
            t = open(pf, encoding="utf-8", errors="replace").read()
            if "document.hidden" in t:
                print(f"[OK] document.hidden guard present in {pf}")
            else:
                print(f"[FAIL] document.hidden guard missing in {pf}")
                ok = False
    return ok

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--default-skin", default="obsidian-linear")
    args = ap.parse_args()
    if args.apply and os.path.isfile(INSTALL_SKINS):
        rc = subprocess.run([sys.executable, INSTALL_SKINS, "--apply", "--default-skin", args.default_skin]).returncode
        if rc != 0:
            sys.exit(rc)
    sys.exit(0 if check() else 1)

if __name__ == "__main__":
    main()
