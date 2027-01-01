#!/usr/bin/env python3
"""Deterministic upgrade of the 34 Nexus/N9K/NX-OS labs from vios/viosl2 -> nxosv9k-10.6.2.F.

Preserves each lab's UUID, coordinates, icons of non-NX-OS nodes, and real existing NX-OS configs
(e.g., Lab_060 dist-sw01/dist-sw02). Translates IOSv stub configs on converted nodes to valid NX-OS
CLI, aligns interface IDs to PNetLab's nxosv9k layout (id=0 mgmt0, id=k Eth1/k), upgrades Lab_007
to a real vPC Domain 10 + Eth1/2 peer-link topology, and refreshes node/link callout cards cleanly.

Usage:
  python3 upgrade-nexus-labs.py --self-test
  python3 upgrade-nexus-labs.py --root /opt/unetlab/labs --dry-run
  python3 upgrade-nexus-labs.py --root /opt/unetlab/labs --apply --manifest-out /tmp/nxos_34.txt
"""

import argparse
import base64
import html as html_mod
import ipaddress
import os
import re
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from collections import defaultdict

NXOS_IMAGE = "nxosv9k-10.6.2.F"
NXOS_ICON = "Switch-2D-DC-NX-Blue-S.svg"
NXOS_QEMU_OPTS = "-machine type=pc,accel=kvm -serial mon:stdio -nographic -enable-kvm -vga none -cpu host,+invtsc,migratable=no"
SOP_FONT = "'Segoe UI', Roboto, Arial, sans-serif"
MONO_FONT = "Consolas, monospace"

# Exact per-basename node selector for the 34 verified Nexus/NX-OS labs (12 unique basenames).
# None = upgrade nodes matching Eth1/x, mgmt0, or spine/leaf/n9k/nxos names (safety: never touch servers/linux/MGMT/ios01).
NEXUS_LAB_SPECS = {
    "Lab_007_Nexus_vPC_Domain_and_Peer_Link_Multi_Chassis_Redundancy.unl": {
        "nodes": {"N9K-A", "N9K-B"},
        "vpc_lab007": True,
    },
    "Lab_060_Multi_Platform_Network.unl": {
        "nodes": {"dist-sw01", "dist-sw02"},
    },
    "Lab_047_aaa_exploration_ios_nxos.unl": {
        "nodes": {"nxos01"},
    },
    "Lab_001_High_Performance_AI_Fabric_with_RoCEv2_Lossless_Ethernet_and_PFC.unl": {
        "nodes": {"AI-Spine-1", "AI-Spine-2", "AI-Leaf-1", "AI-Leaf-2"},
    },
    "Lab_003_Nexus_Dashboard_AI_ML_Network_Fabric_and_GPU_Interconnect.unl": {
        "nodes": {"AI-Spine-1", "AI-Leaf-1", "AI-Leaf-2"},
    },
    "Lab_002_Streaming_Telemetry_and_Congestion_Optimization_for_AI_Workloads.unl": {
        "nodes": {"AI-Leaf"},
    },
    "Lab_002_Cisco_Intersight_AI_Workload_Optimizer_for_Kubernetes_GPU_Clusters.unl": {
        "nodes": {"Fabric-Interconnect"},
    },
    "Lab_002_Multi_Domain_Infrastructure_as_Code_with_Terraform_and_CML2.unl": {
        "nodes": {"Managed-Spine", "Managed-Leaf"},
    },
    "01_CML_Topology.unl": {
        "nodes": {"DC-SPINE-1", "DC-SPINE-2", "DC-LEAF-1", "DC-LEAF-2", "AI-SPINE-1", "AI-SPINE-2", "AI-LEAF-1", "AI-LEAF-2"},
    },
    "Lab_001_Automation_Lab_v3.unl": {
        "nodes": {
            "OOB-MGMT", "WAN",
            "DC1-SPINE1", "DC1-SPINE2",
            "DC1-ABGW1", "DC1-ABGW2", "DC2-VBGW1", "DC2-VBGW2",
            "DC1-LEAF1", "DC1-LEAF2", "DC1-LEAF3", "DC1-LEAF4", "DC1-LEAF5", "DC1-LEAF6",
        },
        "ram_note": "14x NX-OSv9k ~84 GiB full boot — start selectively in pods on 64 GB host",
    },
    "Lab_002_NDFC_Pod_pod_num.unl": {
        "nodes": {
            "OOB-MGMT", "WAN",
            "DC1-SPINE1", "DC1-SPINE2",
            "DC1-ABGW1", "DC1-ABGW2", "DC2-VBGW1", "DC2-VBGW2",
            "DC1-LEAF1", "DC1-LEAF2",
        },
        "ram_note": "10x NX-OSv9k ~60 GiB full boot — start selectively on 64 GB host",
    },
    "Lab_003_Automation_Lab_Pod_pod_num.unl": {
        "nodes": {
            "OOB-MGMT", "POD1-WAN",
            "DC1-SPINE1", "DC1-SPINE2",
            "DC1-ABGW1", "DC1-ABGW2", "DC2-VBGW1", "DC2-VBGW2",
            "DC1-LEAF1", "DC1-LEAF2",
        },
        "ram_note": "10x NX-OSv9k ~60 GiB full boot — start selectively on 64 GB host",
    },
}

DEFAULT_EXCLUDES = ("0 - interview", "0. interview", "0. backup-labs", "scratch")
BAD_ENT_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)[a-zA-Z][a-zA-Z0-9]+;")
UNCLOSED_BR_RE = re.compile(r"<br\b[^>]*?(?<!/)>", re.I)


def dec_data(raw):
    s = (raw or "").strip()
    if not s:
        return "b64", ""
    if "style=" in s or s.startswith("<div"):
        if re.match(r"^(?:&lt;|&#0*60;|&#x0*3c;)", s, re.I):
            return "raw", html_mod.unescape(s)
        return "raw", s
    if re.search(r"(?im)^\s*(hostname |switchname |interface |#!/)", s):
        return "raw", s
    try:
        d = base64.b64decode(s + "=" * ((4 - len(s) % 4) % 4)).decode("utf-8", "replace")
        if "<" not in d and "%3c" in d.lower():
            return "b64", urllib.parse.unquote(d)
        return "b64", d
    except Exception:
        return "raw", s


def enc_data(text, kind="b64"):
    ascii_t = "".join(ch if ord(ch) < 128 else f"&#{ord(ch)};" for ch in (text or ""))
    return base64.b64encode(ascii_t.encode("ascii")).decode("ascii") if kind == "b64" else ascii_t


def mask_to_cidr(mask):
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask.strip()}", strict=False).prefixlen
    except Exception:
        return 24


def is_real_nxos_cfg(txt):
    return bool(re.search(r"(?im)^\s*(switchname |vdc |feature vpc|feature nv overlay|feature lacp|cfs eth distribute|vpc domain)", txt or ""))


def ios_to_nxos_cfg(node_name, ios_cfg, slot_if_map):
    """Translate IOSv stub config into clean NX-OS CLI aligned to real Eth1/x + mgmt0 names."""
    if is_real_nxos_cfg(ios_cfg):
        # Preserve authentic NX-OS configs (e.g. Lab_060 dist-sw01/02); only strip stray leading '-'
        cleaned = re.sub(r"^\s*-\s*\r?\n", "", ios_cfg or "").strip() + "\n"
        return cleaned

    hn = node_name
    mh = re.search(r"(?im)^\s*(?:hostname|switchname)\s+(\S+)", ios_cfg or "")
    if mh:
        hn = mh.group(1)

    parsed_ifs = {}  # key -> {"ip": "x.x.x.x/c", "desc": str}
    cur_if = None
    for raw_ln in (ios_cfg or "").splitlines():
        ln = raw_ln.rstrip()
        if ln.strip() == "!":
            cur_if = None
            continue
        mif = re.match(r"^\s*interface\s+(\S+)", ln, re.I)
        if mif:
            rname = mif.group(1)
            if rname.lower().startswith("loopback"):
                cur_if = "loopback" + rname[8:]
            elif rname.lower() in ("mgmt0", "management0/0"):
                cur_if = "mgmt0"
            elif re.match(r"^GigabitEthernet(\d+)/(\d+)$", rname, re.I):
                m2 = re.match(r"^GigabitEthernet(\d+)/(\d+)$", rname, re.I)
                slot_idx = int(m2.group(1)) * 4 + int(m2.group(2))
                cur_if = slot_if_map.get(str(slot_idx), f"Eth1/{slot_idx + 1}")
            elif re.match(r"^Eth(?:ernet)?1/(\d+)$", rname, re.I):
                num = re.match(r"^Eth(?:ernet)?1/(\d+)$", rname, re.I).group(1)
                cur_if = f"Eth1/{num}"
            else:
                cur_if = None
            if cur_if:
                parsed_ifs.setdefault(cur_if, {})
            continue
        if cur_if:
            mip_m = re.match(r"^\s*ip\s+address\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)", ln, re.I)
            mip_c = re.match(r"^\s*ip\s+address\s+(\d+\.\d+\.\d+\.\d+)/(\d{1,2})", ln, re.I)
            if mip_c:
                parsed_ifs[cur_if]["ip"] = f"{mip_c.group(1)}/{mip_c.group(2)}"
            elif mip_m:
                parsed_ifs[cur_if]["ip"] = f"{mip_m.group(1)}/{mask_to_cidr(mip_m.group(2))}"

    lines = [
        "!",
        f"hostname {hn}",
        "!",
        "no ip domain-lookup",
        "!",
        "line console",
        "  exec-timeout 0",
        "!",
    ]
    for k in sorted(parsed_ifs.keys(), key=lambda x: (0 if x.startswith("loopback") else 1 if x == "mgmt0" else 2, x)):
        ip_s = parsed_ifs[k].get("ip")
        if not ip_s:
            continue
        if k.startswith("loopback"):
            lines.extend([f"interface {k}", f"  ip address {ip_s}", "  no shutdown", "!"])
        elif k == "mgmt0":
            lines.extend(["interface mgmt0", "  vrf member management", f"  ip address {ip_s}", "  no shutdown", "!"])
        elif k.startswith("Eth1/"):
            num = k.split("/")[1]
            lines.extend([f"interface Ethernet1/{num}", "  no switchport", f"  ip address {ip_s}", "  no shutdown", "!"])
    return "\n".join(lines) + "\n"


def lab007_vpc_configs():
    """Authentic NX-OSv9k vPC Domain 10 + Peer-Link Po1 (Eth1/2) + Keepalive (mgmt0) for Lab_007."""
    return {
        "N9K-A": """!
hostname N9K-A
!
feature lacp
feature interface-vlan
feature vpc
!
no ip domain-lookup
!
line console
  exec-timeout 0
!
vlan 10
  name SERVER-HOST-A
!
vpc domain 10
  role priority 100
  peer-keepalive destination 10.1.0.2 source 10.1.0.1 vrf management
  peer-switch
  auto-recovery
!
interface loopback0
  description ROUTER-ID
  ip address 1.1.1.1/32
  no shutdown
!
interface mgmt0
  description VPC-PEER-KEEPALIVE-TO-N9K-B
  vrf member management
  ip address 10.1.0.1/30
  no shutdown
!
interface Ethernet1/1
  description TO-SERVER-HOST-ENS2
  no switchport
  ip address 172.16.10.1/24
  no shutdown
!
interface Ethernet1/2
  description VPC-PEER-LINK-TO-N9K-B-ETH1/2
  switchport
  switchport mode trunk
  channel-group 1 mode active
  no shutdown
!
interface port-channel1
  description VPC-PEER-LINK
  switchport
  switchport mode trunk
  spanning-tree port type network
  vpc peer-link
  no shutdown
!
""",
        "N9K-B": """!
hostname N9K-B
!
feature lacp
feature interface-vlan
feature vpc
!
no ip domain-lookup
!
line console
  exec-timeout 0
!
vlan 10
  name SERVER-HOST-A
!
vpc domain 10
  role priority 200
  peer-keepalive destination 10.1.0.1 source 10.1.0.2 vrf management
  peer-switch
  auto-recovery
!
interface loopback0
  description ROUTER-ID
  ip address 2.2.2.2/32
  no shutdown
!
interface mgmt0
  description VPC-PEER-KEEPALIVE-TO-N9K-A
  vrf member management
  ip address 10.1.0.2/30
  no shutdown
!
interface Ethernet1/1
  description TO-SERVER-HOST-ENS3
  no switchport
  ip address 172.16.11.1/24
  no shutdown
!
interface Ethernet1/2
  description VPC-PEER-LINK-TO-N9K-A-ETH1/2
  switchport
  switchport mode trunk
  channel-group 1 mode active
  no shutdown
!
interface port-channel1
  description VPC-PEER-LINK
  switchport
  switchport mode trunk
  spanning-tree port type network
  vpc peer-link
  no shutdown
!
""",
    }


def remap_nxos_interfaces(nd, used_eth_ceiling=None):
    """Map interfaces cleanly to nxosv9k PNetLab layout: id=0 mgmt0, id=k Eth1/k."""
    slot_map = {}  # old_id -> new_short_name
    if_els = list(nd.findall("interface"))
    # Preserve explicit mgmt0 and Eth1/k first; then map Gi0/x or other ports sequentially
    assigned = {}  # (new_id_int) -> (name, ie)
    deferred = []
    for ie in if_els:
        old_id = (ie.get("id") or "").strip()
        nm = (ie.get("name") or "").strip()
        if nm.lower() in ("mgmt0", "management0/0"):
            assigned[0] = ("mgmt0", ie)
            slot_map[old_id] = "mgmt0"
        elif re.match(r"^Eth(?:ernet)?1/(\d+)$", nm, re.I):
            k = int(re.match(r"^Eth(?:ernet)?1/(\d+)$", nm, re.I).group(1))
            assigned[k] = (f"Eth1/{k}", ie)
            slot_map[old_id] = f"Eth1/{k}"
        else:
            deferred.append((old_id, nm, ie))
    nxt = 1
    for old_id, _nm, ie in deferred:
        while nxt in assigned:
            nxt += 1
        assigned[nxt] = (f"Eth1/{nxt}", ie)
        slot_map[old_id] = f"Eth1/{nxt}"
        nxt += 1
    max_id = max(assigned.keys()) if assigned else 0
    for k, (new_nm, ie) in sorted(assigned.items()):
        ie.set("id", str(k))
        ie.set("name", new_nm)
    eth_cnt = max(8, max_id + 1, used_eth_ceiling or 0)
    nd.set("ethernet", str(eth_cnt))
    return slot_map


def parse_nxos_summary_lines(cfg_text):
    lines = []
    role_tags = []
    if re.search(r"(?im)^\s*vpc domain\s+(\d+)", cfg_text):
        vd = re.search(r"(?im)^\s*vpc domain\s+(\d+)", cfg_text).group(1)
        role_tags.append(f"vPC Dom {vd}")
    if re.search(r"(?im)^\s*feature ospf", cfg_text):
        role_tags.append("OSPF")
    if re.search(r"(?im)^\s*feature hsrp", cfg_text):
        role_tags.append("HSRP")
    if re.search(r"(?im)^\s*feature vpc", cfg_text) and not role_tags:
        role_tags.append("vPC")
    cur_if = None
    ifs = {}
    for ln in (cfg_text or "").splitlines():
        if ln.strip() == "!":
            cur_if = None
            continue
        mif = re.match(r"^\s*interface\s+(\S+)", ln, re.I)
        if mif:
            r = mif.group(1)
            r = r.replace("Ethernet", "Eth").replace("loopback", "Lo").replace("Loopback", "Lo").replace("port-channel", "Po")
            cur_if = r
            ifs.setdefault(cur_if, {})
            continue
        if cur_if:
            mc = re.match(r"^\s*ip\s+address\s+(\d+\.\d+\.\d+\.\d+/\d{1,2})", ln, re.I)
            mm = re.match(r"^\s*ip\s+address\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)", ln, re.I)
            if mc:
                ifs[cur_if]["ip"] = mc.group(1)
            elif mm:
                ifs[cur_if]["ip"] = f"{mm.group(1)}/{mask_to_cidr(mm.group(2))}"
            if re.search(r"vpc peer-link", ln, re.I):
                ifs[cur_if]["note"] = "vPC Peer-Link"
    for k in sorted(ifs.keys()):
        if ifs[k].get("ip"):
            lines.append(f"{k}: {ifs[k]['ip']}")
        elif ifs[k].get("note"):
            lines.append(f"{k}: {ifs[k]['note']}")
    role = "NX-OSv9k 10.6.2.F" + (f" | {' | '.join(role_tags[:2])}" if role_tags else "")
    return role, lines[:7] or ["L2 / Mgmt Pending"]


def build_nxos_card(tid, tname, top, left, z_idx, title, role, lines):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    body = "".join(
        f'<div style="color:#cbd5e1; font-family:{MONO_FONT}; font-size:10px; '
        f'margin:1px 0; line-height:1.25; white-space:nowrap;">{html_mod.escape(ln, quote=False)}</div>'
        for ln in lines
    )
    out = (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:#182232; border:1px solid #38bdf8; border-radius:8px; '
        f'padding:6px 10px; box-shadow:0 4px 6px -1px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; '
        f'margin:0 0 2px 0; line-height:1.25; white-space:nowrap;">{html_mod.escape(title, quote=False)}</div>'
        f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; '
        f'margin:0 0 2px 0; line-height:1.2; white-space:nowrap;">{html_mod.escape(role, quote=False)}</div>'
        f'{body}</div></div>'
    )
    assert "<svg" not in out.lower() and not BAD_ENT_RE.search(out) and not UNCLOSED_BR_RE.search(out)
    ET.fromstring(f"<data>{out}</data>")
    return out


def build_link_badge(tid, tname, top, left, z_idx, ep_a, ep_b, detail):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    hdr = html_mod.escape(f"{ep_a} <-> {ep_b}", quote=False)
    det = html_mod.escape(detail, quote=False)
    out = (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:rgba(15, 23, 42, 0.92); border:1px solid #334155; border-radius:6px; '
        f'padding:3px 7px; box-shadow:0 2px 6px rgba(0, 0, 0, 0.45); text-align:center; box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{MONO_FONT}; font-size:9px; font-weight:700; '
        f'margin:0; line-height:1.2; white-space:nowrap;">{hdr}</div>'
        f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; '
        f'margin:1px 0 0 0; line-height:1.2; white-space:nowrap;">{det}</div>'
        f'</div></div>'
    )
    ET.fromstring(f"<data>{out}</data>")
    return out


def build_ram_notice(tid, top, left, text):
    esc_id = html_mod.escape(str(tid), quote=True)
    out = (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="card_ram_notice" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:1006;">'
        f'<div style="background-color:rgba(30, 27, 15, 0.94); border:1px solid #f59e0b; border-radius:6px; '
        f'padding:5px 10px; box-shadow:0 2px 8px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
        f'<div style="color:#fbbf24; font-family:{SOP_FONT}; font-size:10px; font-weight:700; '
        f'margin:0; white-space:nowrap;">RAM NOTE: {html_mod.escape(text, quote=False)}</div>'
        f'</div></div>'
    )
    ET.fromstring(f"<data>{out}</data>")
    return out


def _style_px(html_s, prop, fallback=0):
    m = re.search(rf"(?<![a-z-]){prop}\s*:\s*(-?\d+(?:\.\d+)?)\s*px", html_s or "", re.I)
    return int(round(float(m.group(1)))) if m else fallback


def _style_z(html_s, fallback=1004):
    m = re.search(r"z-index\s*:\s*(\d+)", html_s or "", re.I)
    return int(m.group(1)) if m else fallback


def upgrade_lab_file(fp, dry_run=False):
    fn = os.path.basename(fp)
    spec = NEXUS_LAB_SPECS.get(fn)
    if not spec:
        return 0
    rt = ET.parse(fp).getroot()
    nodes = rt.findall(".//node")
    nodes_by_id = {str(n.get("id")): n for n in nodes}
    cfgs_by_id = {}
    for c in rt.findall(".//configs/config"):
        cid = str(c.get("id") or "")
        _, txt = dec_data(c.text)
        if cid and txt.strip():
            cfgs_by_id[cid] = txt
    for nid, nd in nodes_by_id.items():
        if nid not in cfgs_by_id and (nd.get("config_data") or "").strip():
            _, txt = dec_data(nd.get("config_data"))
            if txt.strip():
                cfgs_by_id[nid] = txt

    target_names = spec["nodes"]
    upgraded_nodes = {}  # nid -> new_cfg
    upgraded_count = 0
    for nd in nodes:
        nm = (nd.get("name") or "").strip()
        if nm not in target_names:
            continue
        tpl = (nd.get("template") or "").lower()
        if tpl not in ("vios", "viosl2", "nxosv9k"):
            continue
        nid = str(nd.get("id"))
        nd.set("type", "qemu")
        nd.set("template", "nxosv9k")
        nd.set("image", NXOS_IMAGE)
        nd.set("cpu", "2")
        nd.set("ram", "6144")
        nd.set("cpulimit", "0")
        nd.set("console", "telnet")
        nd.set("config", "1")
        nd.set("icon", NXOS_ICON)
        nd.set("qemu_options", NXOS_QEMU_OPTS)
        nd.attrib.pop("qemu_version", None)
        nd.attrib.pop("qemu_nic", None)
        slot_map = remap_nxos_interfaces(nd)
        if spec.get("vpc_lab007"):
            new_cfg = lab007_vpc_configs()[nm]
        else:
            new_cfg = ios_to_nxos_cfg(nm, cfgs_by_id.get(nid, ""), slot_map)
        upgraded_nodes[nid] = new_cfg
        cfgs_by_id[nid] = new_cfg
        upgraded_count += 1

    if not upgraded_count:
        return 0
    if dry_run:
        return upgraded_count

    # For Lab_007: add authentic vPC Peer-Link Eth1/2 <-> Eth1/2 (Po1) if missing
    added_peer_link = None
    if spec.get("vpc_lab007"):
        n_a = next((n for n in nodes if n.get("name") == "N9K-A"), None)
        n_b = next((n for n in nodes if n.get("name") == "N9K-B"), None)
        if n_a is not None and n_b is not None:
            has_e12_a = any(i.get("name") == "Eth1/2" for i in n_a.findall("interface"))
            has_e12_b = any(i.get("name") == "Eth1/2" for i in n_b.findall("interface"))
            if not has_e12_a and not has_e12_b:
                nets_el = rt.find(".//networks")
                if nets_el is None:
                    nets_el = ET.SubElement(rt.find("topology"), "networks")
                max_nid = max((int(nw.get("id")) for nw in nets_el.findall("network") if (nw.get("id") or "").isdigit()), default=0)
                new_net_id = str(max_nid + 1)
                nwe = ET.SubElement(nets_el, "network")
                nwe.set("id", new_net_id)
                nwe.set("type", "bridge")
                nwe.set("name", "vPC-Peer-Link")
                nwe.set("visibility", "0")
                nwe.set("left", "600")
                nwe.set("top", "260")
                for nd_ep in (n_a, n_b):
                    ie = ET.SubElement(nd_ep, "interface")
                    ie.set("id", "2")
                    ie.set("name", "Eth1/2")
                    ie.set("type", "ethernet")
                    ie.set("network_id", new_net_id)
                    ie.set("style", "solid")
                    ie.set("linkstyle", "Straight")
                    ie.set("color", "")
                    ie.set("curviness", "10")
                    ie.set("round", "30")
                added_peer_link = (new_net_id, n_a, n_b)

    # Rebuild single clean <objects><configs> container + sync config_data
    objs = rt.find("objects")
    if objs is None:
        objs = ET.SubElement(rt, "objects")
    stale = [(p, ch) for p in rt.iter() for ch in list(p) if ch.tag == "configs"]
    for p, ch in stale:
        p.remove(ch)
    if cfgs_by_id:
        cfgs_el = ET.SubElement(objs, "configs")
        for cid in sorted(cfgs_by_id.keys(), key=lambda x: int(x) if x.isdigit() else 9999):
            b64 = enc_data(cfgs_by_id[cid], "b64")
            ce = ET.SubElement(cfgs_el, "config")
            ce.set("id", cid)
            ce.text = b64
            if cid in nodes_by_id:
                nodes_by_id[cid].set("config_data", b64)
                nodes_by_id[cid].set("config", "1")

    # Build endpoint lookup for link badges (reflecting real Eth1/x / mgmt0 names)
    net_eps = defaultdict(list)
    for nd in nodes:
        nid = str(nd.get("id"))
        for ie in nd.findall("interface"):
            net_id = (ie.get("network_id") or "").strip()
            if net_id:
                net_eps[net_id].append((nid, nd.get("name") or "", ie.get("name") or ""))

    # Update ip_<NodeName> cards & transit badges for upgraded nodes
    tos_el = objs.find("textobjects")
    if tos_el is None:
        tos_el = ET.SubElement(objs, "textobjects")
    by_name = {(nd.get("name") or "").strip().lower(): str(nd.get("id")) for nd in nodes}
    max_to_id = 0
    has_ram_note = False
    hdr_pos = (400, 30)
    for to in list(tos_el.findall("textobject")):
        tid = str(to.get("id") or "")
        if tid.isdigit():
            max_to_id = max(max_to_id, int(tid))
        if (to.get("type") or "").lower() != "text":
            continue
        tname = (to.get("name") or "").strip()
        de = to.find("data")
        if de is None:
            continue
        kind, h = dec_data(de.text)
        if tname == "card_ram_notice":
            has_ram_note = True
            continue
        if tname == "Lab_Header":
            hdr_pos = (_style_px(h, "left", 400), _style_px(h, "top", 30))
        if tname.lower().startswith("ip_"):
            nid = by_name.get(tname[3:].strip().lower())
            if nid and nid in upgraded_nodes:
                role, lines = parse_nxos_summary_lines(upgraded_nodes[nid])
                top_p = _style_px(h, "top", 100)
                left_p = _style_px(h, "left", 100)
                z_p = _style_z(h, 1004)
                nh = build_nxos_card(tid, tname, top_p, left_p, z_p, nodes_by_id[nid].get("name"), role, lines)
                de.text = enc_data(nh, kind)
        mb = re.match(r"^badge_transit_(\d+)$", tname, re.I)
        if mb:
            net_id = mb.group(1)
            eps = net_eps.get(net_id, [])
            if len(eps) == 2 and any(e[0] in upgraded_nodes for e in eps):
                (n1, _nm1, i1), (n2, _nm2, i2) = eps
                top_p = _style_px(h, "top", 150)
                left_p = _style_px(h, "left", 200)
                z_p = _style_z(h, 1005)
                # Preserve existing detail line if it had a subnet; fix Gi0/x -> Eth1/x in headers!
                det_m = re.findall(r"<div[^>]*>([^<]+)</div>", h)
                det = html_mod.unescape(det_m[-1]).strip() if len(det_m) >= 2 else "NX-OS Link"
                if spec.get("vpc_lab007") and net_id == "1":
                    det = "vPC Keepalive 10.1.0.0/30 (.1 <-> .2)"
                nh = build_link_badge(tid, tname, top_p, left_p, z_p, i1, i2, det)
                de.text = enc_data(nh, kind)

    if added_peer_link is not None:
        new_net_id, n_a, n_b = added_peer_link
        ax, ay = int(round(float(n_a.get("left") or 0))), int(round(float(n_a.get("top") or 0)))
        bx, by = int(round(float(n_b.get("left") or 0))), int(round(float(n_b.get("top") or 0)))
        max_to_id += 1
        te = ET.SubElement(tos_el, "textobject")
        te.set("id", str(max_to_id))
        te.set("name", f"badge_transit_{new_net_id}")
        te.set("type", "text")
        ET.SubElement(te, "data").text = enc_data(
            build_link_badge(max_to_id, f"badge_transit_{new_net_id}", (ay + by) // 2 + 26, (ax + bx) // 2 - 78, 1005, "Eth1/2", "Eth1/2", "Po1 vPC Peer-Link (Trunk)"),
            "raw",
        )

    if spec.get("ram_note") and not has_ram_note:
        max_to_id += 1
        te = ET.SubElement(tos_el, "textobject")
        te.set("id", str(max_to_id))
        te.set("name", "card_ram_notice")
        te.set("type", "text")
        ET.SubElement(te, "data").text = enc_data(build_ram_notice(max_to_id, max(12, hdr_pos[1] - 28), max(40, hdr_pos[0]), spec["ram_note"]), "raw")

    xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(rt, encoding="unicode") + "\n"
    ET.fromstring(xml_out)
    st = os.stat(fp)
    tmp = fp + f".nxos.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml_out)
    try:
        os.chmod(tmp, st.st_mode & 0o777)
        if hasattr(os, "chown"):
            os.chown(tmp, st.st_uid, st.st_gid)
    except OSError:
        pass
    os.replace(tmp, fp)
    return upgraded_count


def run_self_test():
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "Lab_007_Nexus_vPC_Domain_and_Peer_Link_Multi_Chassis_Redundancy.unl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(
                '<lab id="11111111-1111-1111-1111-111111111111" name="Lab_007">'
                '<topology><nodes>'
                '<node id="1" name="N9K-A" type="qemu" template="vios" image="vios-15.9.3-M12" ethernet="8" left="300" top="200">'
                '<interface id="0" name="mgmt0" network_id="1"/><interface id="1" name="Eth1/1" network_id="2"/></node>'
                '<node id="2" name="N9K-B" type="qemu" template="vios" image="vios-15.9.3-M12" ethernet="8" left="700" top="200">'
                '<interface id="0" name="mgmt0" network_id="1"/><interface id="1" name="Eth1/1" network_id="3"/></node>'
                '<node id="3" name="Server-Host" type="qemu" template="linux" ethernet="2" left="500" top="400">'
                '<interface id="0" name="ens2" network_id="2"/><interface id="1" name="ens3" network_id="3"/></node>'
                '</nodes><networks>'
                '<network id="1" type="bridge" visibility="0"/><network id="2" type="bridge" visibility="0"/><network id="3" type="bridge" visibility="0"/>'
                '</networks></topology>'
                '<objects><textobjects>'
                '<textobject id="1" name="ip_N9K-A" type="text"><data>' + enc_data('<div style="top:180px;left:100px;">old</div>', "raw") + '</data></textobject>'
                '<textobject id="2" name="badge_transit_1" type="text"><data>' + enc_data('<div style="top:180px;left:450px;"><div>Gi0/0 &lt;-&gt; Gi0/0</div><div>10.1.0.0/30</div></div>', "raw") + '</data></textobject>'
                '</textobjects></objects></lab>'
            )
        cnt = upgrade_lab_file(p, dry_run=False)
        assert cnt == 2
        rt = ET.parse(p).getroot()
        assert rt.get("id") == "11111111-1111-1111-1111-111111111111"
        n1 = rt.find(".//node[@name='N9K-A']")
        assert n1.get("template") == "nxosv9k" and n1.get("image") == NXOS_IMAGE and n1.get("ram") == "6144"
        assert any(i.get("name") == "Eth1/2" for i in n1.findall("interface"))
        c1 = dec_data(rt.find(".//configs/config[@id='1']").text)[1]
        assert "vpc domain 10" in c1 and "vpc peer-link" in c1
        b1 = dec_data(rt.find(".//textobject[@id='2']/data").text)[1]
        assert "mgmt0 &lt;-&gt; mgmt0" in b1 and "Gi0/0" not in b1
        # Check real NX-OS config preservation & Gi0/x translation
        nx_in = "-\nhostname dist-sw01\nfeature vpc\ninterface Ethernet1/1\n ip address 10.0.0.1/30\n"
        assert ios_to_nxos_cfg("dist-sw01", nx_in, {}) == "hostname dist-sw01\nfeature vpc\ninterface Ethernet1/1\n ip address 10.0.0.1/30\n"
        tr = ios_to_nxos_cfg("DC-SPINE-1", "hostname DC-SPINE-1\ninterface GigabitEthernet0/0\n ip address 10.2.2.1 255.255.255.252\n", {"0": "Eth1/1"})
        assert "interface Ethernet1/1" in tr and "10.2.2.1/30" in tr and "no switchport" in tr
    print("[PASS] upgrade-nexus-labs.py self-tests passed (Lab_007 vPC + peer-link, config preservation, IOS->NX-OS translation, badge refresh).")


def main():
    ap = argparse.ArgumentParser(description="Upgrade 34 Nexus/NX-OS labs from vios/viosl2 -> nxosv9k-10.6.2.F")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--root", default="/opt/unetlab/labs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--manifest-out", default="")
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return
    if not args.dry_run and not args.apply:
        print("Specify --self-test, --dry-run, or --apply.", file=sys.stderr)
        sys.exit(2)

    touched = []
    total_nodes = 0
    for dp, dns, fns in os.walk(args.root):
        dns[:] = sorted(d for d in dns if d.lower() not in DEFAULT_EXCLUDES)
        for fn in sorted(fns):
            if fn not in NEXUS_LAB_SPECS:
                continue
            fp = os.path.join(dp, fn)
            cnt = upgrade_lab_file(fp, dry_run=args.dry_run)
            if cnt:
                rel = os.path.relpath(fp, args.root).replace("\\", "/")
                touched.append((rel, cnt))
                total_nodes += cnt

    if args.manifest_out and args.apply:
        os.makedirs(os.path.dirname(os.path.abspath(args.manifest_out)), exist_ok=True)
        with open(args.manifest_out, "w", encoding="utf-8", newline="\n") as f:
            for rel, _ in touched:
                f.write(rel + "\n")

    print(f"NXOS_UPGRADE ROOT={args.root} MODE={'APPLY' if args.apply else 'DRY_RUN'} LABS={len(touched)} NODES={total_nodes}")
    for rel, cnt in touched:
        print(f"  [{cnt:>2} nodes] {rel}")


if __name__ == "__main__":
    main()
