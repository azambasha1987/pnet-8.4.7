#!/usr/bin/env python3
"""
PNETLab 8.4.6 Comprehensive Lab Sanitizer, Optimizer & Configuration Engine
Maintained in Azam/Patches/ for PNETLab 8.4.6 personal lab environments.
"""

import argparse
import base64
import glob
import hashlib
import html as _html_mod
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET

try:
    import fcntl
except ImportError:
    fcntl = None

VIRTIO_CAPABLE_TEMPLATES = {
    "csr1000v", "csr1000vng", "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "isrv", "c9800cl",
    "catmanager", "catcontrol", "catvalid", "catvedge",
    "vtmgmt", "vtsmart", "vtbond", "vtedge",
    "veloedge", "velogw", "veloorch",
    "versafvnf", "versaana", "versadir",
    "silveredge", "silverorch", "128t",
    "cat9kv", "cat9kvq200", "cat9kvuadp", "ise",
    "cvap", "cwificlient", "wificlient", "wifiap", "wifista",
    "xrv", "veos", "vsrx", "vsrxng", "bigip", "cpsg", "fortinet", "paloalto",
    "vmx", "vqfxre", "linux", "ostinato", "pfsense", "vyos",
}

VMXNET3_TO_VIRTIO_TEMPLATES = {
    "c8000v", "c8000vcm", "catc8k", "catc1k",
    "catalyst8000v", "csr8000v", "csr1000vng", "isrv", "c9800cl",
}

UNSET_NIC_TO_VIRTIO_TEMPLATES = {"ise", "catvedge", "vtedge", "128t"}

# vios / viosl2 / winserver must NEVER use virtio-net-pci — IOSv kernel and
# Windows Server 2012 R2 ADCS golden image lack a bound NetKVM virtio NIC driver.
# Any lab previously processed with an older sanitizer that injected
# virtio-net-pci is healed back to e1000 unconditionally.
VIOS_NIC_TEMPLATES = {"vios", "viosl2", "winserver"}
CAT8K_MIN_RAM_TEMPLATES = {"catc8k", "c8000v", "c8000vcm", "catalyst8000v"}
UNTHROTTLE_MANAGER_TEMPLATES = {"catmanager", "c9800cl", "cat9kv", "cat9kvuadp", "cat9kvq200", "ise", "nxosv9k", "vsrxng", "fmc7", "ftd7", "xrv9k"}
WLC_WIFI_CPU_TEMPLATES = {"c9800cl", "vwlc", "cvap", "cvapvw", "cwificlient", "wificlient", "wifiap", "wifista", "cat9kv", "cat9kvuadp", "cat9kvq200"}

# Cache schema version: bump whenever sanitize_unl_file gains new in-place heals
# (v23: clamp CPSG 6144..8192->4096, FAZ 4097..8192->4096, FGT 2048->1024, and Cat9Kv 12288..16384->18432 floor).
SANITIZER_VERSION = 23

ICON_DIR = "/opt/unetlab/html/images/icons"
ICON_ALIASES = {
    "01-cloud-default.svg": ("Cloud-2D-White-S.svg", "cloud.png"),
}
LEGACY_NODE_ICON_MAP = {
    "router.png": "Router-2D-Gen-White-S.svg",
    "c_router_blue.png": "Router-2D-Gen-White-S.svg",
    "switch l3.png": "Switch-2D-L3-Generic-S.svg",
    "csr1000v.png": "Router-2D-Cat-Blue-S.svg",
    "csrv1000.png": "Router-2D-Cat-Blue-S.svg",
    "c_router_blue2.png": "Router-2D-Cat-Blue-S.svg",
    "vbond.png": "SDWAN-2D-Validator-S.svg",
    "vedge.png": "SDWAN-2D-vEdge-S.svg",
    "vmanage.png": "SDWAN-2D-Manager-S.svg",
    "vsmart.png": "SDWAN-2D-Controller-S.svg",
    "c_server_blue.svg": "c_server_blue.svg",
    "server.png": "c_server.svg",
    "access_point2.png": "WIFI-2D-AccessPoint-S.svg",
    "ap-2d-circle-s.svg": "WIFI-2D-AccessPoint-S.svg",
    "switch-2d-wlc-s.svg": "WIFI-2D-Controller-S.svg",
    "server-2d-win2012-s.svg": "c_server_blue.svg",
    "server-2d-windows-s.svg": "c_server_blue.svg",
    "server-2d-dns-s.svg": "c_server_green.svg",
    "server-2d-forti-s.svg": "c_server_red.svg",
    "server-2d-sec-s.svg": "c_server_red.svg",
    "server-2d-ldap-s.svg": "c_server_green.svg",
    "pc-2d-desktop-generic-s.svg": "c_client.svg",
    "pc-2d-laptop-generic-s.svg": "c_client.svg",
    "pc-2d-desktop-windows-s.svg": "c_client_blue.svg",
    "pc-2d-desktop-linux-s.svg": "c_user.svg",
    "docker.png": "Misc-2D-Docker-S.svg",
    "desktop.png": "c_client_blue.svg",
    "desktop_linux.png": "c_user.svg",
    "ise.png": "Firewall-2D-ISE-S.svg",
}
LEGACY_CLOUD_ICONS = {
    "cloud-1.png",
    "cloud.png",
    "network cloud (white).png",
    "cloud-.png",
    "01-cloud-default.svg",
}
_ICON_INDEX_CACHE = {}


def _modernize_icon_target(elem, cur):
    """Return modernized target icon filename for a node/visible network, or None to keep cur."""
    cl = cur.lower()
    nm = (elem.get("name") or "").strip()
    nml = nm.lower()
    nmu = nm.upper()
    if elem.tag == "network":
        if elem.get("visibility", "1") == "0":
            return None
        if cl in LEGACY_CLOUD_ICONS:
            nty = (elem.get("type") or "").strip().lower()
            if "apt-inet" in nml or "internet" in nml:
                return "Globe-2D-Blue.svg"
            if nty == "nat0" or "mpls" in nml or "wan-cloud-edge" in nml:
                return "Cloud-2D-Blue-S.svg"
            return "Cloud-2D-White-S.svg"
        return None
    if elem.tag != "node":
        return None
    tpl = (elem.get("template") or "").strip().lower()
    if cl == "c_server_blue.svg":
        return None
    if cl in LEGACY_NODE_ICON_MAP:
        return LEGACY_NODE_ICON_MAP[cl]
    if cl in ("server-2d-generic-s.svg", "server-2d-linux-s.svg"):
        if tpl in ("netdevops", "netbox", "sdnmock") or "CLUSTER" in nmu:
            return "c_server-cluster.svg"
        return "c_server.svg"
    if cl == "server_linux.png":
        return "Misc-2D-Docker-S.svg" if tpl in ("docker", "netdevops") else "c_server.svg"
    if cl == "cloud-new.svg":
        return "Cloud-2D-Blue-S.svg" if "cloud" in nml else None
    if cl == "c_user_blue.png":
        if tpl.startswith("win"):
            return "c_client_blue.svg"
        if tpl == "linux":
            return "c_user.svg"
        return "c_client.svg"
    if cl == "c_server_blue.png":
        if tpl == "fmc7":
            return "FMC.png"
        if tpl == "csr1000vng":
            return "Router-2D-Cat-Blue-S.svg"
        if tpl.startswith("win"):
            return "c_server_blue.svg"
        if "WLC" in nmu and tpl in ("vios", "c9800cl", "vwlc"):
            return "WIFI-2D-Controller-S.svg"
        if "DNS" in nmu or "RADIUS" in nmu:
            return "c_server_green.svg"
        if tpl in ("netdevops", "netbox", "sdnmock"):
            return "c_server-cluster.svg"
        return "c_server.svg"
    if cl == "switch-2d-l3-generic-s.svg":
        if tpl == "nxosv9k":
            return "Switch-2D-DC-NX-Blue-S.svg"
        if tpl == "cat9kv":
            return "Switch-2D-Cat9k-Blue-S.svg"
    elif cl == "sdwan-2d-versa-vflexvnf-s.svg" and tpl == "catc8k":
        return "SDWAN-2D-cEdge-8k-S.svg"
    elif cl == "sdwan-2d-versa-analytic-s.svg" and tpl == "telemetry":
        return "Misc-2D-Network-Analyzer-S.svg"
    elif cl == "firewall-2d-asa-s.svg":
        if tpl == "paloalto":
            return "Firewall-2D-PA-S.svg"
        if tpl == "bigip":
            return "Misc-2D-F5-BIG-IP-S.svg"
    return None


def _load_icon_index(icon_dir=ICON_DIR):
    """Return (exact_set, lower_map) for icon_dir, or (None, None) when unavailable."""
    if not icon_dir or not os.path.isdir(icon_dir):
        return None, None
    try:
        st_mtime = os.stat(icon_dir).st_mtime_ns
    except OSError:
        return None, None
    cached = _ICON_INDEX_CACHE.get(icon_dir)
    if cached and cached[0] == st_mtime:
        return cached[1], cached[2]
    try:
        names = {
            fn for fn in os.listdir(icon_dir)
            if os.path.isfile(os.path.join(icon_dir, fn))
        }
    except OSError:
        return None, None
    lower_map = {fn.lower(): fn for fn in names}
    _ICON_INDEX_CACHE[icon_dir] = (st_mtime, names, lower_map)
    return names, lower_map


def _normalize_lab_icons(root, icon_dir=ICON_DIR, target_set=None):
    """Normalize broken/prefixed/case-mismatched and legacy/wrong-vendor node and visible network icons idempotently."""
    if target_set is not None:
        exact_set = set(target_set)
        lower_map = {fn.lower(): fn for fn in exact_set}
    else:
        exact_set, lower_map = _load_icon_index(icon_dir)
    changed = 0
    for elem in list(root.findall(".//node")) + list(root.findall(".//network")):
        orig = elem.get("icon")
        if orig is None:
            continue
        cur = orig.strip()
        if not cur:
            continue
        candidate = re.sub(r"^/?images/icons/", "", cur, flags=re.I)
        # Apply known cross-platform icon aliases (prefer Cloud-2D-White-S.svg, fallback to cloud.png)
        alias_targets = ICON_ALIASES.get(candidate.lower())
        if alias_targets:
            if isinstance(alias_targets, str):
                alias_targets = (alias_targets,)
            for tgt in alias_targets:
                if exact_set is None or tgt in exact_set:
                    candidate = tgt
                    break
        elif exact_set is not None and candidate not in exact_set:
            if candidate.lower() in lower_map:
                candidate = lower_map[candidate.lower()]
        # Apply v20 unified *-2D-*-S.svg modernization rules (only when target icon exists on disk)
        modern = _modernize_icon_target(elem, candidate)
        if modern and (exact_set is None or modern in exact_set):
            candidate = modern
        elif exact_set is not None and candidate not in exact_set:
            # Never replace unknown icons blindly when the target file does not exist
            continue
        if candidate != orig:
            elem.set("icon", candidate)
            changed += 1
    return changed

LOCK_FILE = "/run/lock/pnet-lab-sanitizer.lock"
CACHE_FILE = "/var/cache/pnetlab/sanitizer_cache.json"
FALLBACK_CACHE = "/run/pnet-lab-sanitizer/sanitizer_cache.json"
BACKUP_ROOT = "/var/backups/pnetlab/labs"
GRAPHICAL_CONSOLES = ("vnc", "spice", "rdp")
GRAPHICAL_TEMPLATES = {"win", "win10", "win11", "winserver", "cwificlient", "wificlient", "silverorch", "versadir"}
_TEMPLATE_CONSOLE_CACHE = {}


def _get_template_console(template):
    """Resolve default console type from template YAML when node XML omits console."""
    tl = (template or "").strip().lower()
    if not tl:
        return "telnet"
    if tl in _TEMPLATE_CONSOLE_CACHE:
        return _TEMPLATE_CONSOLE_CACHE[tl]
    for arch in ("intel", "amd"):
        tp = f"/opt/unetlab/html/templates/{arch}/{tl}.yml"
        if os.path.isfile(tp):
            try:
                with open(tp, "r", encoding="utf-8", errors="ignore") as f:
                    m = re.search(r"(?m)^\s*console:\s*[\"']?([a-z0-9_-]+)", f.read(), re.IGNORECASE)
                if m:
                    val = m.group(1).lower()
                    _TEMPLATE_CONSOLE_CACHE[tl] = val
                    return val
            except OSError:
                pass
    val = "vnc" if (tl in GRAPHICAL_TEMPLATES or tl.startswith("win")) else "telnet"
    _TEMPLATE_CONSOLE_CACHE[tl] = val
    return val


def _load_vios_normalizer():
    """Load ensure_vios_no_shutdown from sibling module or installed helper."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (
        os.path.join(here, "vios_config_normalizer.py"),
        "/usr/local/bin/pnet-vios-config-normalize.py",
        "/usr/local/lib/pnet-azam-patches/scripts/vios_config_normalizer.py",
    ):
        if os.path.isfile(cand):
            spec = importlib.util.spec_from_file_location("pnet_vios_norm", cand)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return getattr(mod, "ensure_vios_no_shutdown", None)
    return None


_ENSURE_VIOS_NO_SHUT = _load_vios_normalizer()


def _normalize_b64_vios_config(b64_val):
    """Decode base64 IOSv config, inject missing `no shutdown`, return (b64, changed)."""
    if not b64_val or _ENSURE_VIOS_NO_SHUT is None:
        return b64_val, False
    raw_b64 = b64_val.strip()
    if not raw_b64:
        return b64_val, False
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8", errors="ignore")
    except Exception:
        return b64_val, False
    updated = _ENSURE_VIOS_NO_SHUT(decoded)
    if updated == decoded:
        return b64_val, False
    return base64.b64encode(updated.encode("utf-8")).decode("ascii"), True


_IOL_CUSTOM_VLAN_RE = re.compile(r"(?mi)^([ \t]*vlan[ \t]+(?!(?:1[ \t]*$|internal\b|allocation\b))\d+(?:[-, \t]+\d+)*[ \t]*)$")
_IOL_VTP_MODE_RE = re.compile(r"(?mi)^\s*vtp\s+mode\s+")
_IOL_SWITCHPORT_RE = re.compile(r"(?mi)^\s*switchport\b")


def ensure_iol_l2_vtp_transparent(cfg_text, image_name="", template_name=""):
    """Ensure IOL L2 startup configs defining custom VLANs preserve them across wipe via VTP transparent."""
    if not cfg_text:
        return cfg_text
    is_l2 = (
        "l2" in (image_name or "").lower()
        or "l2" in (template_name or "").lower()
        or bool(_IOL_SWITCHPORT_RE.search(cfg_text))
    )
    if not is_l2:
        return cfg_text
    if _IOL_VTP_MODE_RE.search(cfg_text):
        return cfg_text
    m_vlan = _IOL_CUSTOM_VLAN_RE.search(cfg_text)
    if not m_vlan:
        return cfg_text
    idx = m_vlan.start()
    line_ending = "\r\n" if "\r\n" in cfg_text else "\n"
    prefix = cfg_text[:idx]
    if prefix and not prefix.endswith(("\n", "\r")):
        prefix += line_ending
    return prefix + f"vtp mode transparent{line_ending}!{line_ending}" + cfg_text[idx:]


def _normalize_b64_iol_l2_config(b64_val, image_name="", template_name=""):
    """Decode base64 IOL startup config and inject `vtp mode transparent` if needed."""
    if not b64_val:
        return b64_val, False
    raw_b64 = b64_val.strip()
    if not raw_b64:
        return b64_val, False
    try:
        decoded = base64.b64decode(raw_b64).decode("utf-8", errors="ignore")
    except Exception:
        return b64_val, False
    updated = ensure_iol_l2_vtp_transparent(decoded, image_name=image_name, template_name=template_name)
    if updated == decoded:
        return b64_val, False
    return base64.b64encode(updated.encode("utf-8")).decode("ascii"), True


def _cleanup_stale_lab_locks(labs_root, dry_run=False, min_age_sec=300):
    """Remove unlocked stale zero-byte *.lock.flock debris left by pnetlab-webd."""
    if not labs_root or not os.path.isdir(labs_root):
        return 0
    removed = 0
    now = time.time()
    for root_dir, _, files in os.walk(labs_root):
        for fname in files:
            if not fname.endswith(".lock.flock"):
                continue
            fpath = os.path.join(root_dir, fname)
            try:
                st = os.lstat(fpath)
                if os.path.islink(fpath) or st.st_size != 0 or (now - st.st_mtime) < min_age_sec:
                    continue
            except OSError:
                continue
            fp = None
            try:
                fp = open(fpath, "r+")
                if fcntl is not None:
                    try:
                        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                if not dry_run:
                    os.unlink(fpath)
                removed += 1
            except OSError:
                pass
            finally:
                if fp is not None:
                    try:
                        if fcntl is not None:
                            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                    try:
                        fp.close()
                    except OSError:
                        pass
    return removed


_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _strip_xml_ctrl(raw):
    """Strip invalid XML 1.0 control characters cleanly."""
    return _XML_CTRL_RE.sub("", raw)


def _needs_vios_nic_reverse_heal(node):
    """Return True if node is a QEMU vios/viosl2 node still set to virtio-net-pci."""
    return (
        (node.get("type") or "").lower() == "qemu"
        and (node.get("template") or "").lower() in VIOS_NIC_TEMPLATES
        and (node.get("qemu_nic") or "").strip().lower() == "virtio-net-pci"
    )


def _config_state_sig(unl_path):
    cfg_dir = os.path.join(os.path.dirname(unl_path), "configs")
    if not os.path.isdir(cfg_dir):
        return ""
    try:
        entries = []
        for fn in sorted(os.listdir(cfg_dir)):
            if fn.endswith(".cfg"):
                fp = os.path.join(cfg_dir, fn)
                try:
                    st = os.stat(fp)
                    entries.append(f"{fn}:{st.st_mtime_ns}:{st.st_size}")
                except OSError:
                    pass
        return hashlib.sha256("|".join(entries).encode("utf-8")).hexdigest()[:16]
    except Exception:
        return "err"


def _backup_unl_file(unl_path, backup_root=BACKUP_ROOT):
    if not backup_root:
        return
    try:
        os.makedirs(backup_root, exist_ok=True)
        abs_u = os.path.abspath(unl_path)
        if abs_u.startswith("/opt/unetlab/labs/"):
            rel = os.path.relpath(abs_u, "/opt/unetlab/labs")
        else:
            rel = hashlib.sha256(abs_u.encode("utf-8")).hexdigest()[:12] + "_" + os.path.basename(abs_u)
        dest = os.path.join(backup_root, rel + ".orig")
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(unl_path, dest)
    except Exception:
        pass


def get_cache_path(cache_file=None):
    if cache_file:
        cdir = os.path.dirname(os.path.abspath(cache_file))
        os.makedirs(cdir, mode=0o750, exist_ok=True)
        return cache_file
    try:
        cdir = os.path.dirname(CACHE_FILE)
        os.makedirs(cdir, mode=0o755, exist_ok=True)
        return CACHE_FILE
    except Exception:
        cdir = os.path.dirname(FALLBACK_CACHE)
        os.makedirs(cdir, mode=0o750, exist_ok=True)
        return FALLBACK_CACHE


def load_cache(cache_file=None):
    cpath = get_cache_path(cache_file)
    if os.path.isfile(cpath):
        try:
            with open(cpath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def save_cache(cache, cache_file=None):
    tmp_path = None
    try:
        cpath = get_cache_path(cache_file)
        cdir = os.path.dirname(cpath)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=cdir, prefix=".cache.", suffix=".tmp", delete=False) as tf:
            tmp_path = tf.name
            json.dump(cache, tf)
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, cpath)
        tmp_path = None
    except Exception:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def _get_db_placements(lab_uuid, db_path="/var/lib/pnetlab/db/pnetlab.db"):
    """Read cluster_placements for lab_uuid from read-only SQLite DB (Master only)."""
    if not lab_uuid or not os.path.isfile(db_path):
        return {}
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = conn.execute(
                "SELECT placement_nid, placement_host FROM cluster_placements WHERE placement_lab = ?",
                (lab_uuid,),
            ).fetchall()
            return {str(nid): int(host) for nid, host in rows if host is not None and int(host) > 0}
        finally:
            conn.close()
    except Exception as e:
        print(f"[!] Warning reading DB placements for {lab_uuid}: {e}", file=sys.stderr)
        return {}


def _has_open_files_under(dir_path):
    """Return True if any live process holds an open fd or cwd inside dir_path."""
    abs_dir = os.path.realpath(dir_path).rstrip(os.sep) + os.sep
    for pid_dir in glob.glob("/proc/[0-9]*"):
        try:
            cwd = os.readlink(os.path.join(pid_dir, "cwd"))
            if cwd == abs_dir.rstrip(os.sep) or cwd.startswith(abs_dir):
                return True
        except OSError:
            pass
        for fd_link in glob.glob(os.path.join(pid_dir, "fd", "*")):
            try:
                tgt = os.readlink(fd_link)
                if tgt == abs_dir.rstrip(os.sep) or tgt.startswith(abs_dir):
                    return True
            except OSError:
                pass
    return False


def _cleanup_stale_master_placement_dirs(
    db_path="/var/lib/pnetlab/db/pnetlab.db",
    tmp_root="/opt/unetlab/tmp",
    role_conf="/etc/pnetlab/role.conf",
    dry_run=False,
):
    """Remove leftover stopped /opt/unetlab/tmp/<lab_session>/<node_session> dirs on Master for Satellite-placed nodes (Bug 15)."""
    if os.path.isfile(role_conf):
        try:
            with open(role_conf, "r", encoding="utf-8", errors="ignore") as rf:
                if re.search(r"(?im)^[ \t]*role[ \t]*=[ \t]*satellite\b", rf.read()):
                    return 0
        except OSError:
            pass
    if not os.path.isfile(db_path) or not os.path.isdir(tmp_root):
        return 0
    removed = 0
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = conn.execute(
                "SELECT ns.node_session_lab, ns.node_session_id "
                "FROM node_sessions ns "
                "JOIN lab_sessions ls ON ls.lab_session_id = ns.node_session_lab "
                "JOIN cluster_placements cp ON cp.placement_lab = ls.lab_session_lid AND cp.placement_nid = ns.node_session_nid "
                "WHERE cp.placement_host > 1 "
                "AND COALESCE(ns.node_session_host, 0) > 1 "
                "AND COALESCE(ns.node_session_running, 0) = 0"
            ).fetchall()
        finally:
            conn.close()
    except Exception as e:
        print(f"[!] Warning reading stale placement dirs from DB: {e}", file=sys.stderr)
        return 0

    for lab_sid, node_sid in rows:
        if lab_sid is None or node_sid is None:
            continue
        cand = os.path.join(tmp_root, str(int(lab_sid)), str(int(node_sid)))
        if os.path.islink(cand) or not os.path.isdir(cand):
            continue
        if _has_open_files_under(cand):
            continue
        try:
            if not dry_run:
                shutil.rmtree(cand)
            removed += 1
        except OSError:
            pass
    return removed


def normalize_name(s):
    if not s:
        return ""
    return re.sub(r"[^a-zA-Z0-9]", "", s).lower()


def match_node_to_cfg(node_id, node_name, cfg_map):
    norm_name = normalize_name(node_name)
    if norm_name in cfg_map:
        return cfg_map[norm_name]
    if f"id_{node_id}_{norm_name}" in cfg_map:
        return cfg_map[f"id_{node_id}_{norm_name}"]
    if f"id_{node_id}" in cfg_map:
        return cfg_map[f"id_{node_id}"]
    if normalize_name(f"node{node_id}") in cfg_map:
        return cfg_map[normalize_name(f"node{node_id}")]
    return None


class _LabBusyError(Exception):
    """Raised when a lab .lock.flock is held by an active PNetLab/webd operation."""


def _acquire_lab_flock(unl_path, retries=4, delay=0.05):
    """Non-blocking bounded .lock.flock acquisition so sanitizer never stalls pnetlab-webd."""
    if fcntl is None:
        return None
    flock_path = f"{unl_path}.lock.flock"
    fp = None
    try:
        fp = open(flock_path, "a+")
        if os.name == "posix" and os.geteuid() == 0:
            try:
                import grp, pwd
                os.chown(flock_path, pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
                os.chmod(flock_path, 0o664)
            except Exception:
                pass
        for attempt in range(max(1, retries)):
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fp
            except BlockingIOError:
                if attempt + 1 < retries:
                    time.sleep(delay)
        fp.close()
        raise _LabBusyError(f"Busy lock on {flock_path}")
    except _LabBusyError:
        raise
    except OSError:
        if fp is not None:
            try:
                fp.close()
            except OSError:
                pass
        return None


def sanitize_unl_file(unl_path, upgrade_nic=True, backup_root=BACKUP_ROOT, dry_run=False):
    lab_flock = None
    tmp_path = None
    try:
        orig_st = os.stat(unl_path)
        with open(unl_path, "r", encoding="utf-8", errors="ignore") as f:
            raw_content = f.read()

        # Defer acquiring .lock.flock until we confirm the file actually requires an in-place rewrite.
        clean_content = _strip_xml_ctrl(raw_content)
        modified = False
        changes_in_file = 0

        if clean_content != raw_content:
            modified = True
            changes_in_file += 1

        try:
            root = ET.fromstring(clean_content)
            tree = ET.ElementTree(root)
        except Exception as e:
            print(f"[!] Error parsing XML {unl_path}: {e}")
            return False

        UUID_REGEX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
        lab_id = root.get("id", "")
        if not lab_id or not UUID_REGEX.match(lab_id):
            try:
                rel_path = os.path.relpath(unl_path, "/opt/unetlab/labs").replace("\\", "/")
            except ValueError:
                rel_path = os.path.abspath(unl_path).replace("\\", "/")
            new_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, rel_path))
            root.set("id", new_uuid)
            modified = True
            changes_in_file += 1

        nodes = root.findall(".//node")
        textobjects = root.findall(".//textobject")
        networks = root.findall(".//network")
        if not nodes and not textobjects and not networks and not modified:
            return False

        db_placements = _get_db_placements(root.get("id") or "")
        vios_node_ids = set()
        iol_nodes_meta = {}
        for node in nodes:
            node_id = node.get("id", "?")
            template = (node.get("template") or "").lower()
            ntype = (node.get("type") or "").lower()

            db_host = db_placements.get((node_id or "").strip())
            if db_host and (node.get("cluster_host") or "0").strip() in ("", "0"):
                node.set("cluster_host", str(db_host))
                modified = True
                changes_in_file += 1

            if ntype == "iol":
                if (node.get("ram") or "").strip() == "1024":
                    node.set("ram", "512")
                    modified = True
                    changes_in_file += 1
                iol_nodes_meta[(node_id or "").strip()] = (
                    (node.get("image") or "").lower(),
                    template,
                )
                continue

            if ntype != "qemu":
                continue

            if template in CAT8K_MIN_RAM_TEMPLATES:
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 0 < ram_n < 4096:
                        node.set("ram", "4096")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template in UNTHROTTLE_MANAGER_TEMPLATES:
                if (node.get("cpulimit") or "1").strip() != "0":
                    node.set("cpulimit", "0")
                    modified = True
                    changes_in_file += 1

            if template == "ise":
                try:
                    cpu_n = int((node.get("cpu") or "0").strip() or "0")
                    if 0 < cpu_n < 4:
                        node.set("cpu", "4")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 0 < ram_n < 16384:
                        node.set("ram", "16384")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template == "c9800cl":
                if (node.get("ram") or "").strip() == "8192":
                    node.set("ram", "4096")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template in ("cvap", "cvapvw"):
                if (node.get("ram") or "").strip() == "2048":
                    node.set("ram", "1536")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template in ("cwificlient", "wificlient"):
                if (node.get("ram") or "").strip() == "3072":
                    node.set("ram", "2048")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template == "cpsg":
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 6144 <= ram_n <= 8192:
                        node.set("ram", "4096")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template == "bigip":
                if (node.get("ram") or "").strip() == "4096":
                    node.set("ram", "2048")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1
            elif template == "nxosv9k":
                if (node.get("ram") or "").strip() == "5120":
                    node.set("ram", "6144")
                    modified = True
                    changes_in_file += 1
            elif template == "paloalto":
                if (node.get("ram") or "").strip() == "8192":
                    node.set("ram", "6144")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "4":
                    node.set("cpu", "2")
                    modified = True
                    changes_in_file += 1
            elif template == "fortinet":
                img_lc = (node.get("image") or "").lower()
                if "faz" in img_lc or "fortianalyzer" in img_lc:
                    try:
                        ram_n = int((node.get("ram") or "0").strip() or "0")
                        if (0 < ram_n < 4096) or (4096 < ram_n <= 8192):
                            node.set("ram", "4096")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
                    try:
                        cpu_n = int((node.get("cpu") or "0").strip() or "0")
                        if 0 < cpu_n < 2:
                            node.set("cpu", "2")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
                elif "fgt" in img_lc or "fortigate" in img_lc:
                    try:
                        ram_n = int((node.get("ram") or "0").strip() or "0")
                        if ram_n == 2048:
                            node.set("ram", "1024")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
            elif template in ("cat9kv", "cat9kvuadp", "cat9kvq200"):
                try:
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if 12288 <= ram_n < 18432:
                        node.set("ram", "18432")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass
            elif template == "xrv9k":
                img_lc = (node.get("image") or "").lower()
                if re.search(r"xrv9k[-_]?2[4-9]\.", img_lc):
                    try:
                        ram_n = int((node.get("ram") or "0").strip() or "0")
                        if 0 < ram_n < 20480:
                            node.set("ram", "20480")
                            modified = True
                            changes_in_file += 1
                    except ValueError:
                        pass
            elif template in ("catvalid", "catcontrol"):
                if (node.get("ram") or "").strip() == "2048":
                    node.set("ram", "1024")
                    modified = True
                    changes_in_file += 1
                if (node.get("cpu") or "").strip() == "2":
                    node.set("cpu", "1")
                    modified = True
                    changes_in_file += 1

            if template in VIOS_NIC_TEMPLATES:
                try:
                    eth_n = int((node.get("ethernet") or "0").strip() or "0")
                    ram_n = int((node.get("ram") or "0").strip() or "0")
                    if eth_n >= 9 and 0 < ram_n < 768:
                        node.set("ram", "768")
                        modified = True
                        changes_in_file += 1
                except ValueError:
                    pass

            if template == "vios":
                vios_node_ids.add(node_id.strip())
                cfg_data = node.get("config_data")
                if cfg_data:
                    new_b64, cfg_changed = _normalize_b64_vios_config(cfg_data)
                    if cfg_changed:
                        node.set("config_data", new_b64)
                        modified = True
                        changes_in_file += 1

            if upgrade_nic and template in VIRTIO_CAPABLE_TEMPLATES:
                cur_nic = (node.get("qemu_nic") or "").strip().lower()
                if (
                    cur_nic == "e1000"
                    or (cur_nic == "vmxnet3" and template in VMXNET3_TO_VIRTIO_TEMPLATES)
                    or (cur_nic == "" and template in UNSET_NIC_TO_VIRTIO_TEMPLATES)
                ):
                    node.set("qemu_nic", "virtio-net-pci")
                    modified = True
                    changes_in_file += 1

            # Reverse-heal: vios/viosl2/winserver must use e1000, not virtio-net-pci.
            # Runs unconditionally so cached labs are force-corrected on scan.
            if _needs_vios_nic_reverse_heal(node):
                node.set("qemu_nic", "e1000")
                modified = True
                changes_in_file += 1

            # Clamp role Windows Server 2012 R2 (AD DS/DNS/Root CA/interview) 4097..8192 MB -> 4096 MB
            if template == "winserver":
                _ws_img = (node.get("image") or "").lower()
                if any(tok in _ws_img for tok in ("adcs", "interview", "rootca", "adds", "domain")):
                    _ws_ram_raw = (node.get("ram") or "").strip()
                    if _ws_ram_raw.isdigit() and 4096 < int(_ws_ram_raw) <= 8192:
                        node.set("ram", "4096")
                        modified = True
                        changes_in_file += 1

            opts = node.get("qemu_options") or ""
            raw_console = (node.get("console") or "").strip().lower()
            console = raw_console or _get_template_console(template)
            is_graphical = console in GRAPHICAL_CONSOLES

            new_opts = opts
            if is_graphical and template.startswith("win"):
                if "-vga none" in new_opts and "-nographic" in new_opts:
                    new_opts = re.sub(r"-vga\s+none", "-vga qxl", new_opts)
                    new_opts = re.sub(r"(?:^|\s)-nographic(?=\s|$)", " ", new_opts).strip()
                elif "-vga std" in new_opts:
                    new_opts = re.sub(r"-vga\s+std", "-vga qxl", new_opts)
            if new_opts:
                toks_raw = shlex.split(new_opts) if hasattr(__import__("shlex"), "split") else new_opts.split()
                if not is_graphical:
                    filtered = []
                    ti = 0
                    while ti < len(toks_raw):
                        tl = toks_raw[ti].lower()
                        tn = toks_raw[ti + 1].lower() if ti + 1 < len(toks_raw) else ""
                        if tl == "-device" and (tn == "usb-tablet" or tn.startswith("usb-tablet,")):
                            ti += 2
                            continue
                        if tl == "-usbdevice" and tn in ("tablet", "usb-tablet"):
                            ti += 2
                            continue
                        if tl in ("-usb", "-device=usb-tablet", "-usbdevice=tablet", "-usbdevice=usb-tablet") or tl.startswith("-device=usb-tablet,"):
                            ti += 1
                            continue
                        filtered.append(toks_raw[ti])
                        ti += 1
                    new_opts = shlex.join(filtered)
                new_opts = re.sub(r"(?:^|\s)-no-hpet(?=\s|$)", " ", new_opts).strip()

            if not is_graphical and console in ("telnet", "serial"):
                if template == "bigip":
                    if "-vga none" in new_opts or "-vga cirrus" in new_opts:
                        new_opts = re.sub(r"-vga\s+(?:none|cirrus)", "-vga std", new_opts)
                    if new_opts and "-vga" not in new_opts:
                        new_opts += " -vga std"
                elif "-vga std" in new_opts or "-vga cirrus" in new_opts:
                    new_opts = re.sub(r"-vga\s+(std|cirrus)", "-vga none", new_opts)
                if new_opts:
                    if "-nographic" not in new_opts:
                        new_opts += " -nographic"
                    if "-vga" not in new_opts:
                        new_opts += " -vga none"
            if template == "cpsg" and new_opts:
                if re.search(r"-rtc\s+base=utc\b", new_opts, re.IGNORECASE):
                    new_opts = re.sub(r"-rtc\s+base=utc\b", "-rtc base=2022-12-31", new_opts, flags=re.IGNORECASE)
                elif "-rtc" not in new_opts:
                    new_opts += " -rtc base=2022-12-31"

            if new_opts:
                # Deduplicate repeated -cpu flags (e.g. upstream vtmgmt/vtsmart/vtbond/vtedge/catvedge `-cpu host ... -cpu host`)
                toks = new_opts.split()
                deduped = []
                seen_cpu_flag = False
                ti = 0
                while ti < len(toks):
                    tl = toks[ti].lower()
                    if tl == "-cpu" and ti + 1 < len(toks):
                        if not seen_cpu_flag:
                            deduped.extend([toks[ti], toks[ti + 1]])
                            seen_cpu_flag = True
                        ti += 2
                        continue
                    if tl.startswith("-cpu="):
                        if not seen_cpu_flag:
                            deduped.append(toks[ti])
                            seen_cpu_flag = True
                        ti += 1
                        continue
                    deduped.append(toks[ti])
                    ti += 1
                new_opts = " ".join(deduped)
                if template in WLC_WIFI_CPU_TEMPLATES and not seen_cpu_flag:
                    new_opts = (new_opts + " -cpu host,+invtsc,migratable=no").strip()

            new_opts = re.sub(r"\s+", " ", new_opts).strip()
            if new_opts != opts:
                node.set("qemu_options", new_opts)
                modified = True
                changes_in_file += 1

        lab_dir = os.path.dirname(unl_path)
        cfg_dir = os.path.join(lab_dir, "configs")
        if os.path.isdir(cfg_dir):
            cfgs = [c for c in os.listdir(cfg_dir) if c.endswith(".cfg") and os.path.isfile(os.path.join(cfg_dir, c))]
            if cfgs:
                cfg_files_map = {}
                for c in cfgs:
                    c_path = os.path.join(cfg_dir, c)
                    c_base = os.path.splitext(c)[0]
                    clean_c = re.sub(r"(_startup|_initial|_config|-startup|-initial)$", "", c_base, flags=re.I)
                    cfg_files_map[normalize_name(c_base)] = c_path
                    cfg_files_map[normalize_name(clean_c)] = c_path
                    m = re.match(r"^(\d+)[_-](.*)$", c_base)
                    if m:
                        cfg_files_map[f"id_{m.group(1)}"] = c_path
                        cfg_files_map[f"id_{m.group(1)}_{normalize_name(m.group(2))}"] = c_path

                configs_elem = root.find("configs")
                if configs_elem is None:
                    configs_elem = root.find(".//configs")
                if configs_elem is None:
                    configs_elem = ET.SubElement(root, "configs")

                existing_cfgs = {}
                for c in configs_elem.findall("config"):
                    cid = c.get("id")
                    if cid:
                        existing_cfgs[cid] = c

                for node in nodes:
                    nid = (node.get("id") or "").strip()
                    if not nid:
                        continue
                    nname = node.get("name", "")
                    target_cfg_file = match_node_to_cfg(nid, nname, cfg_files_map)
                    if target_cfg_file and os.path.isfile(target_cfg_file):
                        try:
                            with open(target_cfg_file, "rb") as fp:
                                cfg_bytes = fp.read()
                            if cfg_bytes.strip():
                                b64_content = base64.b64encode(cfg_bytes).decode("ascii")
                                if nid in existing_cfgs:
                                    if existing_cfgs[nid].text != b64_content:
                                        existing_cfgs[nid].text = b64_content
                                        modified = True
                                        changes_in_file += 1
                                else:
                                    cfg_node = ET.SubElement(configs_elem, "config", {"id": nid})
                                    cfg_node.text = b64_content
                                    existing_cfgs[nid] = cfg_node
                                    modified = True
                                    changes_in_file += 1

                                if node.get("config") != "1":
                                    node.set("config", "1")
                                    modified = True
                                    changes_in_file += 1
                        except Exception:
                            pass

        if vios_node_ids or iol_nodes_meta:
            for cfg_node in root.findall(".//config"):
                cid = (cfg_node.get("id") or "").strip()
                if cid in vios_node_ids and cfg_node.text:
                    new_b64, cfg_changed = _normalize_b64_vios_config(cfg_node.text)
                    if cfg_changed:
                        cfg_node.text = new_b64
                        modified = True
                        changes_in_file += 1
                elif cid in iol_nodes_meta and cfg_node.text:
                    iol_img, iol_tpl = iol_nodes_meta[cid]
                    new_b64, cfg_changed = _normalize_b64_iol_l2_config(
                        cfg_node.text, image_name=iol_img, template_name=iol_tpl
                    )
                    if cfg_changed:
                        cfg_node.text = new_b64
                        modified = True
                        changes_in_file += 1

        hdr_changes = _normalize_lab_headings(root, unl_path)
        if hdr_changes:
            modified = True
            changes_in_file += hdr_changes

        icon_changes = _normalize_lab_icons(root)
        if icon_changes:
            modified = True
            changes_in_file += icon_changes

        if modified:
            if dry_run:
                print(f"[DRY-RUN] Would update {unl_path} ({changes_in_file} changes, headings={hdr_changes}, icons={icon_changes})")
                return True
            lab_flock = _acquire_lab_flock(unl_path)
            st_check = os.stat(unl_path)
            if (st_check.st_mtime_ns, st_check.st_size) != (orig_st.st_mtime_ns, orig_st.st_size):
                raise _LabBusyError(f"{unl_path} modified concurrently; deferring rewrite")
            _backup_unl_file(unl_path, backup_root=backup_root)
            tmp_path = f"{unl_path}.tmp.{os.getpid()}"
            tree.write(tmp_path, encoding="utf-8", xml_declaration=True)
            if os.name == "posix":
                try:
                    import grp, pwd
                    uid = pwd.getpwnam("www-data").pw_uid
                    gid = grp.getgrnam("www-data").gr_gid
                    os.chown(tmp_path, uid, gid)
                except Exception:
                    pass
            os.chmod(tmp_path, 0o644)
            os.replace(tmp_path, unl_path)
            tmp_path = None
            print(f"[+] Sanitized & configured {unl_path} ({changes_in_file} changes)")
            return True

    except _LabBusyError:
        raise
    except Exception as e:
        print(f"[!] Warning on {unl_path}: {e}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        if lab_flock is not None:
            try:
                fcntl.flock(lab_flock.fileno(), fcntl.LOCK_UN)
                lab_flock.close()
            except Exception:
                pass
    return False


SOP_HDR_MARKER = "data-pnq-sop-hdr"
SOP_FONT_STACK = "'Segoe UI', Roboto, Arial, sans-serif"
# Lab Process.md Phase 2.3 explicit luminance table
SOP_BRIGHT_BADGES = {
    "#00e5ff", "#ff5252", "#00e676", "#20c997", "#ffab00", "#ffe066",
    "#38bdf8", "#f59e0b", "#f97316", "#22c55e",
}
SOP_DARK_BADGES = {"#a855f7", "#d946ef", "#334155", "#0f172a"}

# Exact allowlist ported from upstream lab-shell.Dbu48uSd.js (bW, mW, wW, R4, kW, yW)
LABSHELL_ALLOWED_TAGS = {
    "p", "br", "span", "div", "strong", "b", "em", "i", "u", "s", "strike", "del",
    "ins", "sub", "sup", "small", "big", "mark", "font", "code", "pre", "blockquote",
    "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "thead",
    "tbody", "tfoot", "tr", "td", "th", "caption", "colgroup", "col", "a", "img",
}
LABSHELL_ALLOWED_CSS = {
    "color", "background-color", "background", "font-size", "font-family", "font-weight",
    "font-style", "font-variant", "text-decoration", "text-decoration-line",
    "text-decoration-color", "text-decoration-style", "text-align", "text-indent",
    "text-transform", "line-height", "letter-spacing", "word-spacing", "white-space",
    "vertical-align", "direction", "margin", "margin-top", "margin-right",
    "margin-bottom", "margin-left", "padding", "padding-top", "padding-right",
    "padding-bottom", "padding-left", "border", "border-top", "border-right",
    "border-bottom", "border-left", "border-color", "border-style", "border-width",
    "border-collapse", "border-radius", "box-shadow", "box-sizing", "width", "height",
    "max-width", "max-height", "display", "list-style-type", "opacity",
}
_LS_DISPLAY_RE = re.compile(r"^(block|inline|inline-block|list-item|table|table-row|table-cell)$", re.I)
_LS_COLOR_RE = re.compile(r"^(#[0-9a-f]{3,8}|[a-z]+|(rgb|rgba|hsl|hsla)\([0-9.,%\s/]+\))$", re.I)
_LS_BAD_VAL_RE = re.compile(r"url\s*\(|image\s*\(|image-set|element\s*\(|expression|javascript:|[<>\\{}@;]|/\*", re.I)
_LS_BOUNDED_RE = re.compile(r"^(margin|padding|border|width|height|max-width|max-height|line-height|letter-spacing|word-spacing|text-indent|font-size|border-radius)")
_LS_NUM_RE = re.compile(r"(-?\d*\.?\d+)\s*(%?)")


def validate_header_sanitizer_compliance(html_str):
    """Return list of violations against lab-shell.Dbu48uSd.js XHTML/CSS allowlists (inner markup)."""
    violations = []
    if not html_str or "<svg" in html_str.lower():
        violations.append("contains_svg_or_empty")
        return violations
    m_outer = re.match(r"^\s*<div\b[^>]*>(.*)</div>\s*$", html_str, re.S | re.I)
    inner = m_outer.group(1) if m_outer else html_str
    for tag in re.findall(r"<\s*([a-z][a-z0-9-]*)\b", inner, re.I):
        if tag.lower() not in LABSHELL_ALLOWED_TAGS:
            violations.append(f"disallowed_tag:{tag}")
    for style_val in re.findall(r'style\s*=\s*"([^"]*)"', inner, re.I):
        for decl in style_val.split(";"):
            if ":" not in decl:
                continue
            prop, val = decl.split(":", 1)
            prop = prop.strip().lower()
            val = val.strip()
            val_clean = re.sub(r"!\s*important\s*$", "", val, flags=re.I).strip()
            if not prop or not val_clean:
                continue
            if len(val_clean) > 200:
                violations.append(f"style_too_long:{prop}")
            elif prop not in LABSHELL_ALLOWED_CSS:
                violations.append(f"disallowed_css:{prop}")
            elif _LS_BAD_VAL_RE.search(val_clean):
                violations.append(f"bad_css_val:{prop}={val_clean}")
            elif prop == "display" and not _LS_DISPLAY_RE.match(val_clean):
                violations.append(f"disallowed_display:{val_clean}")
            elif prop == "background" and not _LS_COLOR_RE.match(val_clean):
                violations.append(f"disallowed_background:{val_clean}")
            elif prop == "background-color" and not _LS_COLOR_RE.match(val_clean):
                violations.append(f"disallowed_bgcolor:{val_clean}")
            elif prop == "font-family" and '"' in val_clean and "'" in val_clean:
                violations.append("mixed_quotes_font_family")
            elif _LS_BOUNDED_RE.match(prop):
                for nm, pct in _LS_NUM_RE.findall(re.sub(r"#[0-9a-f]+", "", val_clean, flags=re.I)):
                    rv = float(nm)
                    if prop.startswith("margin") and rv < 0:
                        violations.append(f"neg_margin:{prop}={val_clean}")
                    elif abs(rv) > (100 if pct else 2000):
                        violations.append(f"out_of_bounds:{prop}={val_clean}")
    return violations


def _decode_textobject_data(raw_str):
    s = (raw_str or "").strip()
    if not s:
        return "empty", ""
    if re.search(r"style", s, re.I):
        if re.match(r"^(?:&lt;|&#0*60;|&#x0*3c;)", s, re.I):
            return "entity", _html_mod.unescape(s)
        return "raw", s
    try:
        pad = s + ("=" * ((4 - len(s) % 4) % 4))
        dec = base64.b64decode(pad).decode("utf-8", errors="replace")
        if "<" not in dec and "%3c" in dec.lower():
            return "b64+url", urllib.parse.unquote(dec)
        return "b64", dec
    except Exception:
        return "raw", s


def _encode_textobject_data(html_str, enc_kind):
    # Always emit ASCII numeric entities (e.g. &#8226; for •) so upstream lab-shell's
    # Latin-1 atob() decoder never produces UTF-8 mojibake (â€¢).
    ascii_html = (html_str or "").encode("ascii", "xmlcharrefreplace").decode("ascii")
    if enc_kind in ("b64", "b64+url"):
        return base64.b64encode(ascii_html.encode("ascii")).decode("ascii")
    return ascii_html


def _normalize_hex_color(raw_val, default="#38bdf8"):
    if not raw_val:
        return default
    s = str(raw_val).strip()
    # Unwrap CSS var(--name, fallback)
    mv = re.search(r"var\([^,]+,\s*([^)]+)\)", s, re.I)
    if mv:
        s = mv.group(1).strip()
    m6 = re.search(r"#([0-9a-f]{6})\b", s, re.I)
    if m6:
        return "#" + m6.group(1).lower()
    m3 = re.search(r"#([0-9a-f]{3})\b", s, re.I)
    if m3:
        h = m3.group(1).lower()
        return "#" + "".join(ch * 2 for ch in h)
    mrgb = re.search(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", s, re.I)
    if mrgb:
        r, g, b = (max(0, min(255, int(mrgb.group(i)))) for i in (1, 2, 3))
        return f"#{r:02x}{g:02x}{b:02x}"
    return default


def _hex_to_rgb(hex_color):
    h = _normalize_hex_color(hex_color, "#38bdf8").lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _badge_fg_for_bg(hex_bg):
    hx = _normalize_hex_color(hex_bg, "#38bdf8")
    if hx in SOP_BRIGHT_BADGES:
        return "#000000"
    if hx in SOP_DARK_BADGES:
        return "#ffffff"
    r, g, b = _hex_to_rgb(hx)
    def _lin(ch):
        v = ch / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    cr_black = (lum + 0.05) / 0.05
    cr_white = 1.05 / (lum + 0.05)
    return "#000000" if cr_black >= cr_white else "#ffffff"


def _derive_track_badge(rel_path):
    rp = (rel_path or "").replace("\\", "/")
    low = rp.lower()
    checks = [
        ("ospfv3", "OSPFV3"),
        ("ospfv2", "OSPFV2"),
        ("ospf", "OSPF"),
        ("ebgp", "EBGP"),
        ("ibgp", "IBGP"),
        ("bgp", "BGP"),
        ("eigrp", "EIGRP"),
        ("mpls", "MPLS L3VPN"),
        ("vrf-lite", "VRF-LITE"),
        ("pbr", "POLICY ROUTING"),
        ("bfd", "BFD"),
        ("ip sla", "IP SLA"),
        ("sdwan", "SD-WAN"),
        ("sd-wan", "SD-WAN"),
        ("sd-access", "SD-ACCESS"),
        ("vxlan", "VXLAN EVPN"),
        ("vpc", "NEXUS VPC"),
        ("evpn", "EVPN"),
        ("multicast", "MULTICAST"),
        ("spanning tree", "SPANNING TREE"),
        ("etherchannel", "ETHERCHANNEL"),
        ("first-hop security", "L2 SECURITY"),
        ("vlan", "VLAN & TRUNKS"),
        ("0 - basics", "FUNDAMENTALS"),
        ("flex links", "CAMPUS RESILIENCE"),
        ("getvpn", "GETVPN"),
        ("dmvpn", "DMVPN"),
        ("flexvpn", "FLEXVPN"),
        ("wireguard", "WIREGUARD"),
        ("anyconnect", "SSL VPN"),
        ("ipsec", "IPSEC VPN"),
        ("autocor", "AUTOCOR • AUTOMATION"),
        ("devcor", "DEVCOR • AUTOMATION"),
        ("ansible", "ANSIBLE"),
        ("terraform", "TERRAFORM"),
        ("docker", "DOCKER NETOPS"),
        ("python", "PYTHON AUTOMATION"),
        ("netconf", "NETCONF • YANG"),
        ("gitops", "GITOPS CI/CD"),
        ("automation", "AUTOMATION"),
        ("8 - f5", "F5 BIG-IP"),
        ("9 - juniper", "JUNIPER"),
        ("3 - security", "SECURITY TRACK"),
        ("4 - wireless", "WIRELESS TRACK"),
        ("2 - dc", "DATA CENTER"),
        ("6 - ai", "AI INFRASTRUCTURE"),
        ("dc & ai", "DC & AI INFRA"),
        ("ai and high-performance", "AI INFRASTRUCTURE"),
        ("7 - cloud", "CLOUD TRACK"),
        ("1 - e i - cert", "ENTERPRISE INFRA"),
        ("switching", "SWITCHING"),
        ("routing", "ROUTING"),
        ("security", "SECURITY"),
        ("wireless", "WIRELESS"),
    ]
    for needle, label in checks:
        if needle in low:
            return label
    return "LAB TOPOLOGY"


def _clean_plain_text(s):
    txt = re.sub(r"<[^>]+>", "", s or "")
    txt = _html_mod.unescape(txt)
    return re.sub(r"\s+", " ", txt).strip()


def _parse_style_px(html_str, prop):
    m = re.search(rf"(?<![a-z-]){re.escape(prop)}\s*:\s*(-?\d+(?:\.\d+)?)\s*px", html_str or "", re.I)
    return float(m.group(1)) if m else None


def _extract_heading_parts(html_str, rel_path, lab_name=""):
    hl = (html_str or "").lower()
    # Accent color: prefer border-top on inner card / outer div, then rect stroke, then border
    accent = None
    for pat in (
        r"border-top\s*:\s*[^;]*(var\([^)]+\)|#[0-9a-f]{3,8}|rgba?\([^)]+\))",
        r"<rect[^>]*\bstroke\s*=\s*\"(#[0-9a-f]{3,8}|rgba?\([^)]+\))\"",
        r"border(?:-color)?\s*:\s*[^;]*(var\([^)]+\)|#[0-9a-f]{3,8}|rgba?\([^)]+\))",
    ):
        ma = re.search(pat, html_str or "", re.I)
        if ma:
            cand = _normalize_hex_color(ma.group(1), "")
            if cand:
                accent = cand
                break
    if not accent:
        accent = "#38bdf8"

    if "<svg" in hl:
        raw_texts = re.findall(r"<text[^>]*>(.*?)</text>", html_str, re.S | re.I)
        parts = [_clean_plain_text(t) for t in raw_texts]
        parts = [p for p in parts if p]
        if len(parts) >= 3:
            badge, title, subtitle = parts[0], parts[1], " • ".join(parts[2:])
        elif len(parts) == 2:
            badge, title, subtitle = parts[0], parts[1], ""
        elif len(parts) == 1:
            badge, title, subtitle = _derive_track_badge(rel_path), parts[0], ""
        else:
            badge, title, subtitle = _derive_track_badge(rel_path), (lab_name or "LAB TOPOLOGY"), ""
        return badge, title, subtitle, accent

    # Non-SVG HTML header: if it already has SOP <span> badge + <p> structure, keep badge separate
    m_outer = re.match(r"^\s*<div\b[^>]*>(.*)</div>\s*$", (html_str or "").strip(), re.S | re.I)
    inner = m_outer.group(1) if m_outer else (html_str or "")
    inner = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", inner, flags=re.S | re.I)
    m_span_badge = re.search(r"<span\b[^>]*>(.*?)</span>", inner, flags=re.S | re.I)
    p_els = [_clean_plain_text(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", inner, flags=re.S | re.I)]
    p_els = [p for p in p_els if p]
    if m_span_badge and p_els:
        badge = _clean_plain_text(m_span_badge.group(1)) or _derive_track_badge(rel_path)
        title = p_els[0]
        subtitle = " | ".join(p_els[1:]) if len(p_els) > 1 else ""
        return badge, title, subtitle, accent
    raw_lines = re.split(r"</(?:p|div)>|<br\s*/?>", inner, flags=re.I)
    lines = [_clean_plain_text(seg) for seg in raw_lines]
    lines = [ln for ln in lines if ln]
    if len(lines) >= 2:
        title, subtitle = lines[0], " | ".join(lines[1:])
    elif len(lines) == 1:
        title, subtitle = lines[0], ""
    else:
        title, subtitle = (lab_name or "LAB TOPOLOGY"), ""
    badge = _derive_track_badge(rel_path)
    return badge, title, subtitle, accent


def _build_sop_heading_html(tid, name, top, left, z_idx, badge, title, subtitle, accent_hex):
    accent = _normalize_hex_color(accent_hex, "#38bdf8")
    r, g, b = _hex_to_rgb(accent)
    badge_fg = _badge_fg_for_bg(accent)
    esc_id = _html_mod.escape(str(tid), quote=True)
    esc_name = _html_mod.escape(str(name or "Lab_Header"), quote=True)
    parts = [
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" {SOP_HDR_MARKER}="1" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)}; padding:0; margin:0; box-sizing:border-box;">'
        f'<div style="display:inline-block; max-width:1280px; text-align:center; padding:8px 22px; '
        f'border-radius:8px; border:1px solid rgba({r}, {g}, {b}, 0.48); border-top:3px solid {accent}; '
        f'background-color:rgba(15, 23, 42, 0.96); box-shadow:0 6px 18px -3px rgba(0, 0, 0, 0.75); '
        f'box-sizing:border-box;">'
    ]
    if badge:
        parts.append(
            f'<div style="margin:0 0 3px 0; text-align:center;">'
            f'<span style="display:inline-block; padding:2px 9px; border-radius:4px; '
            f'background-color:{accent}; color:{badge_fg}; font-family:{SOP_FONT_STACK}; '
            f'font-size:9px; font-weight:700; letter-spacing:1px; line-height:1.2;">'
            f'{_html_mod.escape(badge, quote=False)}</span></div>'
        )
    parts.append(
        f'<p style="text-align:center; font-family:{SOP_FONT_STACK}; font-size:24px; '
        f'font-weight:bold; color:#38bdf8; letter-spacing:2px; margin:0; line-height:1.25;">'
        f'{_html_mod.escape(title, quote=False)}</p>'
    )
    if subtitle:
        parts.append(
            f'<p style="text-align:center; font-family:{SOP_FONT_STACK}; font-size:11px; '
            f'font-weight:600; color:#cbd5e1; letter-spacing:0.4px; margin:3px 0 0 0; line-height:1.3;">'
            f'{_html_mod.escape(subtitle, quote=False)}</p>'
        )
    parts.append("</div></div>")
    return "".join(parts)


def _compute_heading_geometry(root, header_to, badge, title, subtitle, fallback_top=20.0, fallback_left=200.0):
    min_x, max_x, min_y = None, None, None
    def _incl(x1, y1, x2):
        nonlocal min_x, max_x, min_y
        if not (-5000 < x1 < 25000 and -5000 < y1 < 25000):
            return
        min_x = x1 if min_x is None else min(min_x, x1)
        max_x = x2 if max_x is None else max(max_x, x2)
        min_y = y1 if min_y is None else min(min_y, y1)

    for nd in root.findall(".//node"):
        try:
            lx = float(nd.get("left") or "")
            ty = float(nd.get("top") or "")
            _incl(lx, ty, lx + 90.0)
        except ValueError:
            continue

    # Include visible network clouds (visibility="1", e.g. pnet0 breakout cloud) so banners never overlap them.
    for nw in root.findall(".//network"):
        if (nw.get("visibility") or "0").strip() != "1":
            continue
        try:
            lx = float(nw.get("left") or "")
            ty = float(nw.get("top") or "")
            _incl(lx, ty, lx + 90.0)
        except ValueError:
            continue

    for to in root.findall(".//textobject"):
        if to is header_to:
            continue
        de = to.find("data")
        if de is None or not de.text:
            continue
        _, th = _decode_textobject_data(de.text)
        lx = _parse_style_px(th, "left")
        ty = _parse_style_px(th, "top")
        wd = _parse_style_px(th, "width") or 120.0
        if lx is not None and ty is not None:
            _incl(lx, ty, lx + max(20.0, min(wd, 4000.0)))

    title_w = len(title) * 16.2 + 48.0
    sub_w = min(len(subtitle), 175) * 6.4 + 48.0 if subtitle else 0.0
    badge_w = len(badge) * 7.2 + 40.0 if badge else 0.0
    est_w = max(340.0, min(1280.0, max(title_w, sub_w, badge_w)))
    title_lines = max(1, int((len(title) * 16.2 + 1231.0) // 1232.0))
    sub_lines = 0 if not subtitle else max(1, (len(subtitle) + 169) // 170)
    est_h = 20.0 + (19.0 if badge else 0.0) + (30.0 * title_lines) + (16.0 * sub_lines)

    if min_x is None or max_x is None or min_y is None:
        return round(fallback_top), round(fallback_left)
    center_x = (min_x + max_x) / 2.0
    new_left = round(center_x - est_w / 2.0)
    new_top = round(min_y - est_h - 48.0)
    return new_top, new_left


def _normalize_lab_headings(root, unl_path):
    """Normalize lab heading textobjects to unified Lab Process SOP pure-HTML banners.

    Idempotency / User-Edit Guard:
    - Any heading with data-pnq-sop-hdr="1" and NO <svg> is left completely untouched
      so user edits, colors, and dragged coordinates are never overwritten.
    - Any <svg> executive card is ALWAYS converted to sanitizer-safe pure XHTML.
    """
    try:
        rel_path = os.path.relpath(unl_path, "/opt/unetlab/labs").replace("\\", "/")
    except ValueError:
        rel_path = unl_path.replace("\\", "/")
    lab_name = (root.get("name") or os.path.splitext(os.path.basename(unl_path))[0]).strip()

    changed = 0
    for to in root.findall(".//textobject"):
        if (to.get("type") or "").strip().lower() != "text":
            continue
        de = to.find("data")
        if de is None or not (de.text or "").strip():
            continue
        enc_kind, html_str = _decode_textobject_data(de.text)
        hl = html_str.lower()
        tname = (to.get("name") or "").strip()
        is_heading = (
            tname.lower() in ("lab_header", "title banner")
            or "pnq-executive-card" in hl
            or "pnq-header-wrapper" in hl
        )
        if not is_heading:
            continue
        has_svg = "<svg" in hl
        # lab-shell rf() strips custom data-pnq-sop-hdr on older builds, and Chrome CSSOM
        # decomposes `border-top:3px solid` into `border-width:3px 1px 1px; border-style:solid;`.
        # Match both forms plus any pure-HTML styled banner card so user edits/resizes/colors survive.
        is_sop_style_sig = (
            not has_svg
            and re.search(r"background(?:-color)?\s*:\s*rgba\(\s*15\s*,\s*23\s*,\s*42", hl) is not None
            and (
                re.search(r"border-top\s*:\s*3px\s+solid\b", hl) is not None
                or (
                    re.search(r"border-width\s*:\s*3px\b", hl) is not None
                    and re.search(r"border-style\s*:\s*solid\b", hl) is not None
                )
            )
        )
        is_user_styled_card = (
            not has_svg
            and (
                (
                    re.search(r"border-radius\s*:", hl) is not None
                    and re.search(r"background(?:-color)?\s*:", hl) is not None
                    and re.search(r"box-shadow\s*:", hl) is not None
                )
                or (
                    re.search(r"border(?:-top|-width)?\s*:", hl) is not None
                    and re.search(r"background(?:-color)?\s*:", hl) is not None
                )
                or (
                    _parse_style_px(html_str, "width") is not None
                    and _parse_style_px(html_str, "height") is not None
                )
            )
        )
        if not has_svg and (SOP_HDR_MARKER in hl or is_sop_style_sig or is_user_styled_card):
            # Already migrated / user-edited pure-HTML SOP heading — preserve verbatim,
            # EXCEPT: (a) escape any raw non-ASCII inside b64 (prevents lab-shell atob() mojibake),
            # and (b) nudge upward ONLY if un-resized and overlapping a visible network cloud (visibility="1").
            cur_html = html_str
            fixed_here = False
            if enc_kind in ("b64", "b64+url") and any(ord(ch) > 127 for ch in cur_html):
                fixed_here = True
            has_user_size = (
                _parse_style_px(cur_html, "width") is not None
                or _parse_style_px(cur_html, "height") is not None
            )
            if "max-width:1100px" in cur_html and SOP_HDR_MARKER not in hl and not has_user_size:
                cur_html = cur_html.replace("max-width:1100px", "max-width:1280px")
                fixed_here = True
            cur_top = _parse_style_px(cur_html, "top")
            cur_left = _parse_style_px(cur_html, "left")
            if not has_user_size and cur_top is not None and cur_left is not None:
                # Extract actual badge/title/subtitle across SOP markup (badge sits in <span> inside first <div>).
                m_span = re.search(r"<span\b[^>]*>(.*?)</span>", cur_html, re.S | re.I)
                p_texts = [_clean_plain_text(x) for x in re.findall(r"<p\b[^>]*>(.*?)</p>", cur_html, re.S | re.I)]
                p_texts = [x for x in p_texts if x]
                badge_t = _clean_plain_text(m_span.group(1)) if m_span else ""
                title_t = p_texts[0] if p_texts else ""
                sub_t = " | ".join(p_texts[1:]) if len(p_texts) > 1 else ""
                title_w_t = len(title_t) * 16.2 + 48.0
                sub_w_t = min(len(sub_t), 175) * 6.4 + 48.0 if sub_t else 0.0
                badge_w_t = len(badge_t) * 7.2 + 40.0 if badge_t else 0.0
                est_w_t = max(340.0, min(1280.0, max(title_w_t, sub_w_t, badge_w_t)))
                est_h_t = 20.0 + (19.0 if badge_t else 0.0) + 30.0 * max(1, int((len(title_t) * 16.2 + 1231.0) // 1232.0)) + (16.0 if sub_t else 0.0)
                min_cloud_y = None
                for nw in root.findall(".//network"):
                    if (nw.get("visibility") or "0").strip() != "1":
                        continue
                    try:
                        nx = float(nw.get("left") or "")
                        ny = float(nw.get("top") or "")
                    except ValueError:
                        continue
                    if nx + 100.0 >= cur_left and nx <= cur_left + est_w_t and ny + 80.0 >= cur_top and ny <= cur_top + est_h_t + 36.0:
                        min_cloud_y = ny if min_cloud_y is None else min(min_cloud_y, ny)
                if min_cloud_y is not None:
                    safe_top = round(min_cloud_y - est_h_t - 48.0)
                    if safe_top < cur_top:
                        cur_html = re.sub(r"(?<![a-z-])top\s*:\s*-?\d+(?:\.\d+)?px", f"top:{safe_top}px", cur_html, count=1, flags=re.I)
                        fixed_here = True
            if fixed_here:
                new_enc = _encode_textobject_data(cur_html, enc_kind)
                if (de.text or "").strip() != new_enc.strip():
                    de.text = new_enc
                    changed += 1
            continue

        badge, title, subtitle, accent = _extract_heading_parts(html_str, rel_path, lab_name=lab_name)
        tid = (to.get("id") or "1").strip()
        m_z = re.search(r"z-index\s*:\s*(\d+)", html_str, re.I)
        z_idx = int(m_z.group(1)) if m_z else 1000
        old_top = _parse_style_px(html_str, "top")
        old_left = _parse_style_px(html_str, "left")
        new_top, new_left = _compute_heading_geometry(
            root, to, badge, title, subtitle,
            fallback_top=(old_top if old_top is not None else 20.0),
            fallback_left=(old_left if old_left is not None else 200.0),
        )
        new_html = _build_sop_heading_html(tid, tname or "Lab_Header", new_top, new_left, z_idx, badge, title, subtitle, accent)
        viols = validate_header_sanitizer_compliance(new_html)
        if viols:
            raise ValueError(f"Generated SOP heading failed lab-shell allowlist on {unl_path}: {viols}")
        new_encoded = _encode_textobject_data(new_html, enc_kind)
        if (de.text or "").strip() != new_encoded.strip():
            de.text = new_encoded
            changed += 1
    return changed


def _run_target(target, upgrade_nic, cache_file=None, backup_root=BACKUP_ROOT, dry_run=False):
    if os.path.isfile(target) and target.endswith(".unl"):
        try:
            sanitized = sanitize_unl_file(target, upgrade_nic=upgrade_nic, backup_root=backup_root, dry_run=dry_run)
        except _LabBusyError as e:
            print(f"[*] Deferred busy lab {target}: {e}")
            return 0
        if not dry_run:
            try:
                cache = load_cache(cache_file)
                st = os.stat(target)
                cache[os.path.abspath(target)] = {
                    "mtime_ns": st.st_mtime_ns,
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                    "cfg_sig": _config_state_sig(target),
                    "v": SANITIZER_VERSION,
                }
                save_cache(cache, cache_file)
            except Exception:
                pass
        print(f"Done. Result: {'Would update' if (dry_run and sanitized) else ('Updated' if sanitized else 'No changes needed')}")
        return 0

    if not os.path.isdir(target):
        print(f"Error: Target {target} is neither a .unl file nor a directory.")
        return 1

    print(f"[*] Scanning labs in {target}...")
    cache = load_cache(cache_file)
    count = 0
    total = 0
    skipped = 0
    dirty_since_save = 0

    for root_dir, _, files in os.walk(target):
        for fname in files:
            if fname.endswith(".unl"):
                total += 1
                full_p = os.path.join(root_dir, fname)
                abs_p = os.path.abspath(full_p)
                try:
                    st = os.stat(full_p)
                    cfg_sig = _config_state_sig(full_p)
                    c_entry = cache.get(abs_p)
                    if (
                        not dry_run
                        and c_entry
                        and c_entry.get("v") == SANITIZER_VERSION
                        and c_entry.get("mtime_ns", c_entry.get("mtime")) == st.st_mtime_ns
                        and c_entry.get("size") == st.st_size
                        and c_entry.get("cfg_sig", "") == cfg_sig
                    ):
                        skipped += 1
                        continue
                except OSError:
                    continue

                try:
                    san_res = sanitize_unl_file(full_p, upgrade_nic=upgrade_nic, backup_root=backup_root, dry_run=dry_run)
                    if san_res is True:
                        count += 1
                    elif san_res is None:
                        continue
                except _LabBusyError:
                    continue

                if not dry_run:
                    try:
                        new_st = os.stat(full_p)
                        cache[abs_p] = {
                            "mtime_ns": new_st.st_mtime_ns,
                            "mtime": new_st.st_mtime,
                            "size": new_st.st_size,
                            "cfg_sig": _config_state_sig(full_p),
                            "v": SANITIZER_VERSION,
                        }
                        dirty_since_save += 1
                        if dirty_since_save >= 50:
                            save_cache(cache, cache_file)
                            dirty_since_save = 0
                    except OSError:
                        pass

    if not dry_run and dirty_since_save > 0:
        save_cache(cache, cache_file)

    if not dry_run:
        locks_cleaned = _cleanup_stale_lab_locks(target)
        if locks_cleaned:
            print(f"[+] Cleaned {locks_cleaned} stale .lock.flock files in {target}.")
        tmp_cleaned = _cleanup_stale_master_placement_dirs()
        if tmp_cleaned:
            print(f"[+] Removed {tmp_cleaned} stale Master workspace dir(s) for Satellite-placed nodes (Bug 15).")
    print(f"[SUCCESS] {'[DRY-RUN] ' if dry_run else ''}Scanned {total} labs. Skipped (unchanged): {skipped}. Processed: {total - skipped}. {'Would sanitize' if dry_run else 'Sanitized'}: {count} labs.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="PNET-GO Lab Sanitizer & Config Auto-Embedder")
    parser.add_argument("target", nargs="?", default="/opt/unetlab/labs", help="Target .unl file or directory")
    parser.add_argument("--keep-e1000", action="store_true", help="Do not upgrade e1000 NICs to virtio-net-pci")
    parser.add_argument("--no-backup", action="store_true", help="Do not write .orig backups (used in temporary tests)")
    parser.add_argument("--dry-run", action="store_true", help="Report planned changes without modifying files or cache")
    parser.add_argument("--cache-file", default=None, help="Custom cache JSON file path")
    args = parser.parse_args()

    upgrade_nic = not args.keep_e1000
    backup_root = None if (args.no_backup or args.dry_run) else BACKUP_ROOT

    lock_fp = None
    if not args.dry_run and fcntl is not None and os.name == "posix":
        os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
        try:
            lock_fp = open(LOCK_FILE, "w")
            fcntl.flock(lock_fp.fileno(), fcntl.LOCK_EX)
        except OSError as e:
            print(f"[!] Could not acquire sanitizer lock {LOCK_FILE}: {e}", file=sys.stderr)
            return 1

    try:
        return _run_target(args.target, upgrade_nic, cache_file=args.cache_file, backup_root=backup_root, dry_run=args.dry_run)
    finally:
        if lock_fp is not None:
            try:
                fcntl.flock(lock_fp.fileno(), fcntl.LOCK_UN)
                lock_fp.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
