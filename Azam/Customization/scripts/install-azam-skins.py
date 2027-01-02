#!/usr/bin/env python3
"""install-azam-skins.py — Standalone Installer, Verifier & Rollback Tool for Azam/Customization.

Deploys the 7 Distinct Dark Studio Skins (Option B: Animated Login Halo + Static High-Speed Workspace)
without altering stock PNetLab themes or requiring any extra background services.

Usage:
  python3 Azam/Customization/scripts/install-azam-skins.py --apply
  python3 Azam/Customization/scripts/install-azam-skins.py --apply --default-skin crimson-ops
  python3 Azam/Customization/scripts/install-azam-skins.py --check
  python3 Azam/Customization/scripts/install-azam-skins.py --dry-run
  python3 Azam/Customization/scripts/install-azam-skins.py --rollback
"""

import argparse
import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CUSTOM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
CSS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-azam-skins.css")
JS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-azam-skins.js")
DEF_CSS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-default-themes.css")
DEF_JS_SRC = os.path.join(CUSTOM_DIR, "overlays", "pnetlab-default-themes.js")
CUSTOM_ICONS_SRC = os.path.join(CUSTOM_DIR, "custom-icons")
ICON_DST_DIR = "/opt/unetlab/html/images/icons"

CSS_REL = "/assets-common/css/pnetlab-azam-skins.css"
JS_REL = "/assets-common/js/pnetlab-azam-skins.js"
DEF_CSS_REL = "/assets-common/css/pnetlab-default-themes.css"
DEF_JS_REL = "/assets-common/js/pnetlab-default-themes.js"

BLOCK_START = "<!-- AZAM-CUSTOMIZATION-SKINS -->"
BLOCK_END = "<!-- /AZAM-CUSTOMIZATION-SKINS -->"
BLOCK_RE = re.compile(
    r"(?:\n[ \t]*)?" + re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"(?:[ \t]*\n)?",
    re.DOTALL,
)

VALID_SKINS = (
    "",
    "obsidian-linear",
    "cobalt-synth",
    "oled-steel",
    "violet-cyber",
    "crimson-ops",
    "amber-forge",
    "acid-matrix",
)
APT_HOOK_PATH = "/etc/apt/apt.conf.d/99-azam-customization-skins"
STAGE_DIR = "/usr/local/lib/pnet-azam-customization"
SKIN_CONF_PATH = "/etc/pnetlab/azam-skin.conf"


def log(msg, tag="INFO"):
    print(f"[{tag}] {msg}")


ROLE_CONF_PATH = "/etc/pnetlab/role.conf"


def is_satellite_role(root="/"):
    """Return True when <root>/etc/pnetlab/role.conf explicitly declares role = satellite."""
    rp = _rp(root, ROLE_CONF_PATH)
    if not os.path.isfile(rp):
        return False
    try:
        raw = open(rp, "r", encoding="utf-8", errors="ignore").read()
        return bool(re.search(r"(?m)^[ \t]*role[ \t]*=[ \t]*satellite[ \t]*$", raw, re.I))
    except Exception:
        return False


def _rp(root, abs_path):
    if root == "/":
        return abs_path
    return os.path.join(root, abs_path.lstrip("/").replace("/", os.sep))


def _sha8(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def _atomic_write(path, content, mode=0o644, chown_www=True):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if chown_www and os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            import grp, pwd
            os.chown(path, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
        except Exception:
            pass


def discover_html_targets(root):
    candidates = [
        _rp(root, "/opt/unetlab/html/login/index.html"),
        _rp(root, "/opt/unetlab/html/main/index.html"),
        _rp(root, "/opt/unetlab/html/console/console.html"),
        _rp(root, "/opt/unetlab/html/console/captures.html"),
    ]
    candidates.extend(sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html"))))
    seen = []
    for p in candidates:
        if os.path.isfile(p) and p not in seen:
            seen.append(p)
    return seen


def render_head_block(css_ver, js_ver, default_skin, def_css_ver=None, def_js_ver=None):
    lines = [BLOCK_START]
    if default_skin:
        lines.append(f'<meta name="azam-default-skin" content="{default_skin}">')
    lines.append(f'<link rel="stylesheet" href="{CSS_REL}?v={css_ver}">')
    if def_css_ver:
        lines.append(f'<link rel="stylesheet" href="{DEF_CSS_REL}?v={def_css_ver}">')
    lines.append(f'<script src="{JS_REL}?v={js_ver}"></script>')
    if def_js_ver:
        lines.append(f'<script src="{DEF_JS_REL}?v={def_js_ver}"></script>')
    lines.append(BLOCK_END)
    return "\n\t" + "\n\t".join(lines) + "\n"


def _strip_block(text):
    out = BLOCK_RE.sub("\n", text)
    return re.sub(r"\n{2,}(</head>)", r"\n\1", out)


def _read_persisted_skin(root):
    conf = _rp(root, SKIN_CONF_PATH)
    if os.path.isfile(conf):
        try:
            raw = open(conf, "r", encoding="utf-8", errors="ignore").read()
            m = re.search(r"(?m)^[ \t]*default_skin[ \t]*=[ \t]*([A-Za-z0-9_-]*)", raw)
            if m and m.group(1) in VALID_SKINS:
                return m.group(1)
        except Exception:
            pass
    for rel in ("/opt/unetlab/html/login/index.html", "/opt/unetlab/html/main/index.html"):
        hp = _rp(root, rel)
        if os.path.isfile(hp):
            try:
                raw = open(hp, "r", encoding="utf-8", errors="ignore").read()
                m = re.search(r'<meta\s+name=["\']azam-default-skin["\']\s+content=["\']([A-Za-z0-9_-]+)["\']', raw)
                if m and m.group(1) in VALID_SKINS:
                    return m.group(1)
            except Exception:
                pass
    return ""


def _stage_bundle(stage_dir=STAGE_DIR):
    os.makedirs(stage_dir, exist_ok=True)
    for sub in ("overlays", "scripts", "data", "custom-icons"):
        src_sub = os.path.join(CUSTOM_DIR, sub)
        dst_sub = os.path.join(stage_dir, sub)
        if os.path.isdir(src_sub):
            tmp_sub = f"{dst_sub}.tmp.{os.getpid()}"
            old_sub = f"{dst_sub}.old.{os.getpid()}"
            for p_rm in (tmp_sub, old_sub):
                if os.path.exists(p_rm):
                    shutil.rmtree(p_rm, ignore_errors=True)
            shutil.copytree(
                src_sub,
                tmp_sub,
                ignore=lambda _d, names: [n for n in names if n == "__pycache__" or n.endswith(".pyc")],
            )
            try:
                if os.path.exists(dst_sub):
                    os.replace(dst_sub, old_sub)
                os.replace(tmp_sub, dst_sub)
            except Exception:
                if os.path.exists(old_sub) and not os.path.exists(dst_sub):
                    os.replace(old_sub, dst_sub)
                shutil.rmtree(tmp_sub, ignore_errors=True)
                raise
            if os.path.exists(old_sub):
                shutil.rmtree(old_sub, ignore_errors=True)
    for sname in ("install-azam-skins.py", "prune-icons.py"):
        sp = os.path.join(stage_dir, "scripts", sname)
        if os.path.isfile(sp):
            os.chmod(sp, 0o755)


def apply_or_check(root="/", default_skin=None, dry_run=False, check_mode=False):
    if not all(os.path.isfile(p) for p in (CSS_SRC, JS_SRC, DEF_CSS_SRC, DEF_JS_SRC)):
        log("Missing overlay CSS/JS files in Azam/Customization/overlays/", "WARN")
        return False

    skin_conf = _rp(root, SKIN_CONF_PATH)
    if default_skin is None:
        resolved_skin = _read_persisted_skin(root)
    else:
        resolved_skin = default_skin
        if not dry_run and not check_mode:
            if resolved_skin:
                os.makedirs(os.path.dirname(skin_conf), exist_ok=True)
                _atomic_write(skin_conf, f"default_skin={resolved_skin}\n", 0o644, chown_www=False)
            elif os.path.isfile(skin_conf):
                os.remove(skin_conf)
            # Keep eve-pnet server-authoritative studio-skin.json in sync with CLI --default-skin
            if root == "/":
                import json, time
                eve_skin_path = _rp(root, "/opt/unetlab/data/eve-pnet/studio-skin.json")
                if os.path.isdir(os.path.dirname(eve_skin_path)):
                    existing = {}
                    if os.path.isfile(eve_skin_path):
                        try:
                            loaded = json.load(open(eve_skin_path, "r", encoding="utf-8"))
                            if isinstance(loaded, dict):
                                existing = loaded
                        except Exception:
                            existing = {}
                    data = {
                        "skin": resolved_skin,
                        "explicit": True,
                        "updated_by": "install-azam-skins.py",
                        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    }
                    for k in ("login_layout", "login_halo"):
                        if k in existing:
                            data[k] = existing[k]
                    payload = json.dumps(data, indent=2) + "\n"
                    _atomic_write(eve_skin_path, payload, 0o644, chown_www=False)

    css_ver = _sha8(CSS_SRC)
    js_ver = _sha8(JS_SRC)
    def_css_ver = _sha8(DEF_CSS_SRC)
    def_js_ver = _sha8(DEF_JS_SRC)
    css_dst = _rp(root, "/opt/unetlab/html" + CSS_REL)
    js_dst = _rp(root, "/opt/unetlab/html" + JS_REL)
    def_css_dst = _rp(root, "/opt/unetlab/html" + DEF_CSS_REL)
    def_js_dst = _rp(root, "/opt/unetlab/html" + DEF_JS_REL)

    ok = True
    for src, dst, label in (
        (CSS_SRC, css_dst, "CSS overlay"),
        (JS_SRC, js_dst, "JS overlay"),
        (DEF_CSS_SRC, def_css_dst, "Default-theme CSS overlay"),
        (DEF_JS_SRC, def_js_dst, "Default-theme JS overlay"),
    ):
        src_txt = open(src, "r", encoding="utf-8").read().replace("\r\n", "\n")
        cur_txt = open(dst, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n") if os.path.isfile(dst) else None
        if cur_txt == src_txt:
            log(f"{label} up to date: {dst}", "OK")
        else:
            ok = False
            if check_mode or dry_run:
                log(f"{label} missing or out of date: {dst}", "WARN" if check_mode else "PLAN")
            else:
                _atomic_write(dst, src_txt, 0o644)
                log(f"Installed {label}: {dst}", "APPLIED")

    targets = discover_html_targets(root)
    if not targets:
        log("No PNetLab HTML targets found under root.", "WARN")
        return False

    block = render_head_block(css_ver, js_ver, resolved_skin, def_css_ver, def_js_ver)
    for html_path in targets:
        raw = open(html_path, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        if "</head>" not in raw:
            log(f"Skipping {html_path} (no </head> marker)", "WARN")
            continue
        cleaned = _strip_block(raw)
        desired = re.sub(r"\n?[ \t]*</head>", block + "</head>", cleaned, count=1)
        if raw == desired:
            log(f"HTML hook verified: {html_path}", "OK")
        else:
            ok = False
            if check_mode or dry_run:
                log(f"HTML hook needs update: {html_path}", "WARN" if check_mode else "PLAN")
            else:
                bak_dir = _rp(root, "/var/lib/azam-customization/backups")
                bak_path = os.path.join(bak_dir, os.path.relpath(html_path, _rp(root, "/")).replace(os.sep, "__") + ".orig")
                os.makedirs(bak_dir, exist_ok=True)
                if not os.path.exists(bak_path):
                    shutil.copy2(html_path, bak_path)
                _atomic_write(html_path, desired, 0o644)
                log(f"Updated HTML hook: {html_path}", "APPLIED")

    # Stage bundle to /usr/local/lib/pnet-azam-customization/ and install APT post-upgrade self-heal hook
    if root == "/" and os.name != "nt" and os.path.isdir("/etc/apt/apt.conf.d"):
        if not dry_run and not check_mode and os.path.realpath(CUSTOM_DIR) != os.path.realpath(STAGE_DIR):
            _stage_bundle(STAGE_DIR)
        staged_script = os.path.join(STAGE_DIR, "scripts", "install-azam-skins.py")
        # Serialize with pnet-azam-selfheal via /run/lock/pnet-azam-patches.lock so index.html edits never race.
        hook_cmd = (
            'DPkg::Post-Invoke { "'
            f"flock -w 120 /run/lock/pnet-azam-patches.lock python3 '{staged_script}' --apply >/dev/null 2>&1 || true"
            '"; };\n'
        )
        cur_hook = open(APT_HOOK_PATH, "r", encoding="utf-8").read() if os.path.isfile(APT_HOOK_PATH) else None
        if cur_hook != hook_cmd:
            ok = False
            if check_mode or dry_run:
                log(f"APT post-upgrade hook missing/stale: {APT_HOOK_PATH}", "WARN" if check_mode else "PLAN")
            else:
                _atomic_write(APT_HOOK_PATH, hook_cmd, 0o644, chown_www=False)
                log(f"Installed APT self-heal hook: {APT_HOOK_PATH}", "APPLIED")

    if root == "/" and check_mode:
        for src, dst in (
            (CSS_SRC, os.path.join(STAGE_DIR, "overlays", "pnetlab-azam-skins.css")),
            (JS_SRC, os.path.join(STAGE_DIR, "overlays", "pnetlab-azam-skins.js")),
            (DEF_CSS_SRC, os.path.join(STAGE_DIR, "overlays", "pnetlab-default-themes.css")),
            (DEF_JS_SRC, os.path.join(STAGE_DIR, "overlays", "pnetlab-default-themes.js")),
            (os.path.abspath(__file__), os.path.join(STAGE_DIR, "scripts", "install-azam-skins.py")),
            (os.path.join(CUSTOM_DIR, "scripts", "prune-icons.py"), os.path.join(STAGE_DIR, "scripts", "prune-icons.py")),
            (os.path.join(CUSTOM_DIR, "data", "pruned-icons.txt"), os.path.join(STAGE_DIR, "data", "pruned-icons.txt")),
        ):
            if not os.path.isfile(dst) or _sha8(dst) != _sha8(src):
                log(f"Staged bundle out of sync: {dst}", "WARN")
                ok = False
        if os.path.isdir(CUSTOM_ICONS_SRC):
            for fn in sorted(os.listdir(CUSTOM_ICONS_SRC)):
                if fn.lower().endswith((".svg", ".png")):
                    s_ic = os.path.join(CUSTOM_ICONS_SRC, fn)
                    d_ic = os.path.join(STAGE_DIR, "custom-icons", fn)
                    if not os.path.isfile(d_ic) or _sha8(d_ic) != _sha8(s_ic):
                        log(f"Staged custom icon out of sync: {d_ic}", "WARN")
                        ok = False

    # Deploy custom SVGs/PNGs from Azam/Customization/custom-icons/ (persists across APT upgrades)
    icon_target = _rp(root, ICON_DST_DIR)
    if os.path.isdir(CUSTOM_ICONS_SRC) and os.path.isdir(icon_target):
        for fn in sorted(os.listdir(CUSTOM_ICONS_SRC)):
            if not fn.lower().endswith((".svg", ".png")):
                continue
            src_ic = os.path.join(CUSTOM_ICONS_SRC, fn)
            dst_ic = os.path.join(icon_target, fn)
            if not os.path.isfile(src_ic):
                continue
            src_bytes = open(src_ic, "rb").read()
            cur_bytes = open(dst_ic, "rb").read() if os.path.isfile(dst_ic) else None
            if cur_bytes == src_bytes:
                log(f"Custom icon up to date: {dst_ic}", "OK")
            else:
                ok = False
                if check_mode or dry_run:
                    log(f"Custom icon missing or out of date: {dst_ic}", "WARN" if check_mode else "PLAN")
                else:
                    if fn.lower().endswith(".svg"):
                        _atomic_write(dst_ic, src_bytes.decode("utf-8"), 0o644)
                    else:
                        tmp_ic = f"{dst_ic}.tmp.{os.getpid()}"
                        with open(tmp_ic, "wb") as bf:
                            bf.write(src_bytes)
                        os.chmod(tmp_ic, 0o644)
                        os.replace(tmp_ic, dst_ic)
                        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
                            try:
                                import grp, pwd
                                os.chown(dst_ic, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
                            except Exception:
                                pass
                    log(f"Installed custom icon: {dst_ic}", "APPLIED")

    # Enforce pruned icon list on live hosts (idempotent, reference-gated; survives pnetlab-go APT upgrades)
    prune_ok = True
    prune_script = os.path.join(CUSTOM_DIR, "scripts", "prune-icons.py")
    if root == "/" and os.path.isdir("/opt/unetlab/html/images/icons") and os.path.isfile(prune_script):
        import subprocess
        p_flag = "--check" if check_mode else ("--dry-run" if dry_run else "--apply")
        rc = subprocess.run([sys.executable, prune_script, p_flag], check=False).returncode
        if rc != 0:
            ok = False
            prune_ok = False
    return ok if check_mode else prune_ok


def rollback(root="/", dry_run=False):
    css_dst = _rp(root, "/opt/unetlab/html" + CSS_REL)
    js_dst = _rp(root, "/opt/unetlab/html" + JS_REL)
    def_css_dst = _rp(root, "/opt/unetlab/html" + DEF_CSS_REL)
    def_js_dst = _rp(root, "/opt/unetlab/html" + DEF_JS_REL)
    for html_path in discover_html_targets(root):
        raw = open(html_path, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        cleaned = _strip_block(raw)
        if cleaned != raw:
            if dry_run:
                log(f"Would strip Azam skin hook from {html_path}", "PLAN")
            else:
                _atomic_write(html_path, cleaned, 0o644)
                log(f"Removed Azam skin hook: {html_path}", "ROLLBACK")

    for dst in (css_dst, js_dst, def_css_dst, def_js_dst):
        if os.path.isfile(dst):
            if dry_run:
                log(f"Would remove {dst}", "PLAN")
            else:
                os.remove(dst)
                log(f"Removed {dst}", "ROLLBACK")

    skin_conf = _rp(root, SKIN_CONF_PATH)
    if os.path.isfile(skin_conf):
        if dry_run:
            log(f"Would remove {skin_conf}", "PLAN")
        else:
            os.remove(skin_conf)
            log(f"Removed {skin_conf}", "ROLLBACK")

    if root == "/":
        eve_skin_path = _rp(root, "/opt/unetlab/data/eve-pnet/studio-skin.json")
        if os.path.isfile(eve_skin_path):
            if dry_run:
                log(f"Would clear skin/explicit in {eve_skin_path}", "PLAN")
            else:
                import json, time
                existing = {}
                try:
                    loaded = json.load(open(eve_skin_path, "r", encoding="utf-8"))
                    if isinstance(loaded, dict):
                        existing = loaded
                except Exception:
                    existing = {}
                data = {
                    "skin": "",
                    "explicit": False,
                    "updated_by": "install-azam-skins.py",
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
                for k in ("login_layout", "login_halo"):
                    if k in existing:
                        data[k] = existing[k]
                _atomic_write(eve_skin_path, json.dumps(data, indent=2) + "\n", 0o644, chown_www=False)
                log(f"Cleared studio-skin.json skin/explicit: {eve_skin_path}", "ROLLBACK")

    if root == "/" and os.path.isdir(STAGE_DIR):
        if dry_run:
            log(f"Would remove staged bundle {STAGE_DIR}", "PLAN")
        else:
            shutil.rmtree(STAGE_DIR, ignore_errors=True)
            log(f"Removed staged bundle {STAGE_DIR}", "ROLLBACK")

    if root == "/" and os.path.isfile(APT_HOOK_PATH):
        if dry_run:
            log(f"Would remove {APT_HOOK_PATH}", "PLAN")
        else:
            os.remove(APT_HOOK_PATH)
            log(f"Removed {APT_HOOK_PATH}", "ROLLBACK")
    return True


def main():
    parser = argparse.ArgumentParser(description="Azam/Customization 7 Dark Studio Skins & Default Theme Polish Installer")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="Install/update overlays and HTML hooks")
    group.add_argument("--check", action="store_true", help="Verify installation without modifying files")
    group.add_argument("--dry-run", action="store_true", help="Preview changes without writing")
    group.add_argument("--rollback", action="store_true", help="Cleanly remove Azam/Customization hooks and files")
    parser.add_argument("--default-skin", default=None, choices=VALID_SKINS, help="Optional default skin for fresh browsers (preserves existing choice when omitted)")
    parser.add_argument("--force-satellite", action="store_true", help="Apply/check UI overlays even when /etc/pnetlab/role.conf sets role = satellite")
    parser.add_argument("--root", default="/", help="Target root filesystem (default: /)")
    args = parser.parse_args()

    default_skin = args.default_skin
    if args.rollback:
        ok = rollback(root=args.root, dry_run=False)
        sys.exit(0 if ok else 1)

    if not args.force_satellite and is_satellite_role(args.root):
        log(f"Skipping UI overlays: {ROLE_CONF_PATH} declares role = satellite (pass --force-satellite to override).", "SKIP")
        sys.exit(0)

    if not (args.apply or args.check or args.dry_run):
        args.check = True

    ok = apply_or_check(
        root=args.root,
        default_skin=default_skin,
        dry_run=args.dry_run,
        check_mode=args.check,
    )
    if args.check:
        if ok:
            log("[CHECK OK] Azam/Customization Studio skins verified.", "OK")
            sys.exit(0)
        log("[CHECK FAIL] Azam/Customization Studio skins missing or out of sync.", "WARN")
        sys.exit(1)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
