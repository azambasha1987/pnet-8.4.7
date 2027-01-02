#!/usr/bin/env python3
"""prune-icons.py — Idempotent, Reference-Gated, Upgrade-Safe Icon Pruner for PNetLab 8.4.7.

Removes only exact filenames listed in Azam/Customization/data/pruned-icons.txt
from /opt/unetlab/html/images/icons/, while refusing to delete any icon that is
actively referenced by labs, templates, or runtime UI/JSON files.
Subdirectories (including mono-dark/) are never touched.

Usage:
  python3 prune-icons.py --dry-run
  python3 prune-icons.py --apply [--no-backup]
  python3 prune-icons.py --check
  python3 prune-icons.py --rollback /root/backups/pre-icon-cleanup-<TS>.tar.gz
"""

import argparse
import glob
import json
import os
import re
import sys
import tarfile
import time
import xml.etree.ElementTree as ET

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CUSTOM_DIR = os.path.dirname(SCRIPT_DIR)
DEFAULT_LIST = os.path.join(CUSTOM_DIR, "data", "pruned-icons.txt")
ICON_DIR = "/opt/unetlab/html/images/icons"
BACKUP_DIR = "/root/backups"


def log(msg, level="INFO"):
    print(f"[{level}] {msg}")


def _rp(root, path):
    if root == "/":
        return path
    return os.path.join(root, path.lstrip("/"))


def load_prune_list(list_path):
    if not os.path.isfile(list_path):
        raise FileNotFoundError(f"Prune list not found: {list_path}")
    items = []
    seen = set()
    with open(list_path, "r", encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            name = raw.strip()
            if not name or name.startswith("#"):
                continue
            if "/" in name or "\\" in name or "\x00" in name or name in (".", ".."):
                raise ValueError(f"Unsafe filename on line {lineno} of {list_path}: {name!r}")
            if name not in seen:
                seen.add(name)
                items.append(name)
    return items


def _collect_json_strings(obj, out):
    if isinstance(obj, str):
        s = re.sub(r"^/?images/icons/", "", obj.strip(), flags=re.I)
        if s:
            out.add(s)
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_json_strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_json_strings(v, out)


def collect_protected_refs(root="/", candidate_names=None):
    """Return dict filename -> set(reason) for any icon referenced live on disk."""
    cand_set = set(candidate_names) if candidate_names is not None else None
    protected = {}

    def mark(name, reason):
        clean = re.sub(r"^/?images/icons/", "", (name or "").strip(), flags=re.I)
        if not clean:
            return
        if cand_set is not None and clean not in cand_set:
            return
        protected.setdefault(clean, set()).add(reason)

    # 1. All .unl labs
    labs_root = _rp(root, "/opt/unetlab/labs")
    if os.path.isdir(labs_root):
        for dp, _, files in os.walk(labs_root):
            for fn in files:
                if not fn.endswith(".unl"):
                    continue
                fp = os.path.join(dp, fn)
                try:
                    r = ET.parse(fp).getroot()
                except Exception:
                    continue
                for el in r.findall(".//node") + r.findall(".//network"):
                    ic = el.get("icon")
                    if ic:
                        mark(ic, f"lab:{fn}")

    # 2. All YAML templates (recursively across /opt/unetlab/html/templates/**, e.g. templates/device/*.yml)
    seen_tpl_files = set()
    for td_rel in ("/opt/unetlab/html/templates/intel", "/opt/unetlab/html/templates/amd", "/opt/unetlab/html/templates"):
        td = _rp(root, td_rel)
        if not os.path.isdir(td):
            continue
        for dp, _, files in os.walk(td):
            for fn in files:
                if not fn.endswith(".yml"):
                    continue
                fp = os.path.join(dp, fn)
                if not os.path.isfile(fp):
                    continue
                rfp = os.path.realpath(fp)
                if rfp in seen_tpl_files:
                    continue
                seen_tpl_files.add(rfp)
                try:
                    txt = open(fp, "r", encoding="utf-8", errors="ignore").read()
                except Exception:
                    continue
                for m in re.finditer(r'^\s*icon\s*:\s*["\']?([^"\'\r\n#]+)', txt, re.M):
                    mark(m.group(1), f"tpl:{fn}")

    # 3. Exact JSON string matches (pnetlab-template-icons.json & ishare2/devices.json)
    for json_rel in (
        "/opt/unetlab/html/themes/default/js/pnetlab-template-icons.json",
        "/opt/unetlab/html/ishare2/devices.json",
    ):
        jp = _rp(root, json_rel)
        if os.path.isfile(jp):
            try:
                data = json.load(open(jp, "r", encoding="utf-8"))
                vals = set()
                _collect_json_strings(data, vals)
                tag = os.path.basename(jp)
                for s in vals:
                    mark(s, f"json:{tag}")
            except Exception as exc:
                log(f"Could not parse {jp} ({exc}); skipping JSON check.", "WARN")

    # 4. Exact quoted filename matches in runtime JS bundles
    js_globs = [
        _rp(root, "/opt/unetlab/html/themes/default/islands/js/lab-shell*.js"),
        _rp(root, "/opt/unetlab/html/themes/default/islands/js/labs-workspace*.js"),
        _rp(root, "/opt/unetlab/html/assets-common/js/pnetlab-azam-skins.js"),
    ]
    quoted_re = re.compile(r'["\'](?:[^"\'\\]*/)?([^"\'/\\]+\.(?:png|svg|jpg|jpeg|gif|webp))["\']', re.I)
    for pat in js_globs:
        for fp in glob.glob(pat):
            if fp.endswith(".orig") or not os.path.isfile(fp):
                continue
            try:
                txt = open(fp, "r", encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            tag = os.path.basename(fp)
            for m in quoted_re.finditer(txt):
                mark(m.group(1), f"js:{tag}")

    return protected


def _has_existing_backup(backup_dir):
    return bool(glob.glob(os.path.join(backup_dir, "pre-icon-cleanup-*.tar.gz")))


def _create_full_backup(icon_dir, backup_dir):
    os.makedirs(backup_dir, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    out = os.path.join(backup_dir, f"pre-icon-cleanup-{ts}.tar.gz")
    tmp = f"{out}.tmp.{os.getpid()}"
    with tarfile.open(tmp, "w:gz") as tf:
        for entry in sorted(os.listdir(icon_dir)):
            full = os.path.join(icon_dir, entry)
            tf.add(full, arcname=entry)
    os.chmod(tmp, 0o600)
    os.replace(tmp, out)
    log(f"Created full icon backup: {out}", "BACKUP")
    return out


def rollback_icons(tarball_path, icon_dir):
    if not os.path.isfile(tarball_path):
        log(f"Backup tarball not found: {tarball_path}", "WARN")
        return False
    os.makedirs(icon_dir, exist_ok=True)
    real_icon = os.path.realpath(icon_dir)
    with tarfile.open(tarball_path, "r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            dest = os.path.realpath(os.path.join(real_icon, m.name))
            if not (dest == real_icon or dest.startswith(real_icon + os.sep)):
                raise ValueError(f"Unsafe tarball member path: {m.name!r}")
        tf.extractall(real_icon, members=members)
    if os.name == "posix":
        try:
            import grp, pwd
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            for dp, dns, fns in os.walk(real_icon):
                os.chown(dp, uid, gid)
                for fn in fns:
                    fp = os.path.join(dp, fn)
                    os.chown(fp, uid, gid)
                    os.chmod(fp, 0o644)
        except Exception:
            pass
    log(f"Restored icons from {tarball_path} into {real_icon}.", "ROLLBACK")
    return True


def run_prune(root="/", list_path=DEFAULT_LIST, icon_dir=None, backup_dir=BACKUP_DIR, dry_run=False, check_mode=False, no_backup=False):
    target_dir = icon_dir or _rp(root, ICON_DIR)
    if not os.path.isdir(target_dir):
        log(f"Icon directory not found: {target_dir}", "WARN")
        return False

    candidates = load_prune_list(list_path)
    present = [fn for fn in candidates if os.path.isfile(os.path.join(target_dir, fn))]
    if not present:
        log(f"All {len(candidates)} pruned icons already absent from {target_dir}.", "OK")
        return True

    protected = collect_protected_refs(root=root, candidate_names=present)
    to_delete = []
    skipped = []
    for fn in present:
        if fn in protected:
            skipped.append((fn, sorted(protected[fn])[:3]))
        else:
            to_delete.append(fn)

    for fn, reasons in skipped:
        log(f"Protected active ref (skipping): {fn} -> {','.join(reasons)}", "PROTECTED")

    if not to_delete:
        log(f"0 deletable icons remain ({len(skipped)} protected by active refs).", "OK")
        return True

    if check_mode:
        log(f"{len(to_delete)} pruned icon(s) still present in {target_dir} (--check failed): {to_delete[:8]}", "WARN")
        return False
    if dry_run:
        log(f"[DRY-RUN] Would delete {len(to_delete)} icon(s) from {target_dir} ({len(skipped)} protected).", "PLAN")
        return True

    if not no_backup and root == "/" and not _has_existing_backup(backup_dir):
        _create_full_backup(target_dir, backup_dir)

    removed = 0
    for fn in to_delete:
        fp = os.path.join(target_dir, fn)
        # Double-check symlink safety: only remove regular files inside target_dir
        if os.path.isfile(fp) and not os.path.islink(fp):
            os.remove(fp)
            removed += 1

    log(f"Removed {removed} outdated/EOL/duplicate icon(s) from {target_dir} ({len(skipped)} protected).", "APPLIED")
    return True


def main():
    ap = argparse.ArgumentParser(description="Reference-gated, upgrade-safe PNetLab 8.4.7 icon pruner")
    grp_m = ap.add_mutually_exclusive_group()
    grp_m.add_argument("--apply", action="store_true")
    grp_m.add_argument("--check", action="store_true")
    grp_m.add_argument("--dry-run", action="store_true")
    grp_m.add_argument("--rollback", metavar="TARBALL")
    ap.add_argument("--root", default="/")
    ap.add_argument("--list", default=DEFAULT_LIST)
    ap.add_argument("--icon-dir", default=None)
    ap.add_argument("--backup-dir", default=BACKUP_DIR)
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args()

    if args.rollback:
        target_dir = args.icon_dir or _rp(args.root, ICON_DIR)
        sys.exit(0 if rollback_icons(args.rollback, target_dir) else 1)

    ok = run_prune(
        root=args.root,
        list_path=args.list,
        icon_dir=args.icon_dir,
        backup_dir=args.backup_dir,
        dry_run=args.dry_run,
        check_mode=args.check,
        no_backup=args.no_backup,
    )
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
