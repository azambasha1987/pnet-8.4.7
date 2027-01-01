#!/usr/bin/env python3
"""Deterministic, multi-vendor per-lab Hostname, IP & Protocol Card Enrichment Engine (Phase 2).

Strictly obeys AGENTS.md Section 1 & Lab Process.md:
  - NEVER overwrites, modifies, or truncates original .unl files.
  - Writes `<Original_Lab_Name> - Redesigned.unl` alongside the original with a fresh UUID.
  - Excludes `0 - Interview`, `0. Interview`, `0. Backup-Labs`, `scratch`, and `*- Redesigned.unl`.
  - Pure XHTML dark-slate cards, zero <svg>, single-quoted font-family, ASCII-only inside base64,
    zero HTML named entities (&bull;, &harr;, &nbsp;), strict self-closing <br/>, 1:1 data-path parity.

Usage:
  python3 enrich-lab-cards.py --self-test
  python3 enrich-lab-cards.py --root /opt/unetlab/labs --dry-run --report-csv /tmp/r9_dryrun.csv
  python3 enrich-lab-cards.py --apply-file "/path/to/Lab.unl" [--upgrade-lab006-nxosv9k]
"""

import argparse
import base64
import csv
import html as html_mod
import ipaddress
import os
import re
import sys
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

DEFAULT_EXCLUDES = (
    "0 - interview",
    "0. interview",
    "0. backup-labs",
    "scratch",
)

BAD_NAMED_ENTITY_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)[a-zA-Z][a-zA-Z0-9]+;")
UNCLOSED_BR_RE = re.compile(r"<br\b[^>]*?(?<!/)>", re.I)
_LEGACY_ENTITY_MAP = {
    "&nbsp;": " ",
    "&harr;": "&lt;-&gt;",
    "&rarr;": "-&gt;",
    "&larr;": "&lt;-",
    "&bull;": "&#8226;",
    "&middot;": "&#183;",
    "&mdash;": "&#8212;",
    "&ndash;": "&#8211;",
    "&hellip;": "...",
    "&lsquo;": "'",
    "&rsquo;": "'",
    "&ldquo;": "&quot;",
    "&rdquo;": "&quot;",
    "&trade;": "(TM)",
    "&copy;": "(C)",
    "&reg;": "(R)",
    "&times;": "x",
    "&minus;": "-",
    "&plusmn;": "+/-",
}


def sanitize_legacy_textobject_html(html_s):
    """Clean unclosed <br>, HTML named entities, double-escaped arrows, and stale labels."""
    if not html_s:
        return html_s

    def _fix_br(m):
        tag = m.group(0)
        if tag.rstrip().endswith("/>"):
            return tag
        return tag[:-1].rstrip() + "/>"

    def _fix_entity(m):
        ent = m.group(0)
        low = ent.lower()
        if low in _LEGACY_ENTITY_MAP:
            return _LEGACY_ENTITY_MAP[low]
        dec = html_mod.unescape(ent)
        if dec == ent:
            return ent
        return "".join(
            html_mod.escape(ch, quote=False) if ord(ch) < 128 else f"&#{ord(ch)};"
            for ch in dec
        )

    out = UNCLOSED_BR_RE.sub(_fix_br, html_s)
    out = BAD_NAMED_ENTITY_RE.sub(_fix_entity, out)
    out = (
        out.replace("&amp;lt;--&amp;gt;", "&lt;-&gt;")
        .replace("&lt;--&gt;", "&lt;-&gt;")
        .replace("Host: R7-SAT", "")
        .replace("Operational Vector (UP)", "Verified Link")
        .replace("Operational Vector", "Link")
    )
    return out


def _remove_all_configs(rt):
    """Remove ALL <configs> containers anywhere under <lab> (e.g. <lab><configs> AND <objects><configs>)."""
    stale = [(parent, ch) for parent in rt.iter() for ch in list(parent) if ch.tag == "configs"]
    for parent, ch in stale:
        parent.remove(ch)
IP4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?\b")
GEN_NODE_RE = re.compile(
    r"(L2 Switch Trunk/Access|L3 Core/Edge Router|Router Node|Switch Node|Device Node|Node Role|Host:\s*R7-SAT)",
    re.I,
)
GEN_LINK_RE = re.compile(r"Operational Vector", re.I)
NXOS_IF_RE = re.compile(r"\b(mgmt0|Eth(?:ernet)?1/\d+)\b")
SOP_FONT = "'Segoe UI', Roboto, Arial, sans-serif"
MONO_FONT = "Consolas, monospace"

IOS_TEMPLATES = {"vios", "viosl2", "iol", "cat9kv", "c9800cl", "csr1000v", "csr1000vng", "c8000v", "dynamips", "c7200", "c3725"}
NXOS_TEMPLATES = {"nxosv9k", "nxosv", "nxos"}
XR_TEMPLATES = {"xrv9k", "xrv"}
ASA_TEMPLATES = {"asav", "asa", "ftd7", "ftd", "fmc7", "fmc"}
LINUX_TEMPLATES = {"linux", "docker", "ubuntu", "netdevops", "pnet-netdevops", "alpine", "kali", "frr", "vyos"}
VPCS_TEMPLATES = {"vpcs"}
FGT_TEMPLATES = {"fortinet", "fgt", "faz"}
PAN_TEMPLATES = {"paloalto", "panos", "panorama"}
JUNOS_TEMPLATES = {"vmx", "vsrx", "vqfx", "vjunos", "junos"}
F5_TEMPLATES = {"bigip", "f5"}
CP_TEMPLATES = {"cpsg", "checkpoint"}
HOST_TEMPLATES = LINUX_TEMPLATES | VPCS_TEMPLATES | {"win", "win10", "win11", "winserver", "cwificlient"}


def mask_to_cidr(mask_str):
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask_str.strip()}", strict=False).prefixlen
    except Exception:
        return None


def short_if(name):
    s = (name or "").strip()
    if not s:
        return ""
    for pat, rep in (
        (r"^TenGigabitEthernet", "Te"),
        (r"^GigabitEthernet", "Gi"),
        (r"^FastEthernet", "Fa"),
        (r"^Ethernet", "Eth"),
        (r"^Port-channel", "Po"),
        (r"^Loopback", "Lo"),
        (r"^Management", "Mgmt"),
        (r"^MgmtEth", "Mg"),
        (r"^Tunnel", "Tu"),
        (r"^Vlan", "Vl"),
        (r"^gigabitethernet", "Gi"),
        (r"^fastethernet", "Fa"),
        (r"^tengigabitethernet", "Te"),
        (r"^ethernet", "Eth"),
        (r"^loopback", "Lo"),
        (r"^vlan", "Vl"),
        (r"^port-channel", "Po"),
        (r"^nve", "nve"),
    ):
        if re.match(pat, s):
            return re.sub(pat, rep, s)
    return s


def decode_data(raw):
    s = (raw or "").strip()
    if not s:
        return "raw", ""
    if re.search(r"style=", s, re.I) or s.startswith("<div"):
        if re.match(r"^(?:&lt;|&#0*60;|&#x0*3c;)", s, re.I):
            return "entity", html_mod.unescape(s)
        return "raw", s
    if re.search(r"(?im)^\s*(hostname |switchname |interface |set pcname |ip address )", s):
        return "raw", s
    try:
        pad = s + "=" * ((4 - (len(s) % 4)) % 4)
        dec = base64.b64decode(pad).decode("utf-8", errors="replace")
        if "<" not in dec and "%3c" in dec.lower():
            return "b64+url", urllib.parse.unquote(dec)
        return "b64", dec
    except Exception:
        return "raw", s


def encode_data(text, enc_kind="b64"):
    """ASCII-safe encoding per AGENTS.md §5 & Lab Process.md §2."""
    ascii_text = "".join(ch if ord(ch) < 128 else f"&#{ord(ch)};" for ch in (text or ""))
    if enc_kind in ("b64", "b64+url"):
        return base64.b64encode(ascii_text.encode("ascii")).decode("ascii")
    return ascii_text


def strip_tags(h):
    t = re.sub(r"<br\s*/?>|</(?:p|div|li|tr)>", "\n", h or "", flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t]+", " ", t).strip()


def parse_style_px(html_str, prop, fallback=0):
    m = re.search(rf"(?<![a-z-]){prop}\s*:\s*(-?\d+(?:\.\d+)?)\s*px", html_str or "", re.I)
    return int(round(float(m.group(1)))) if m else fallback


def parse_z(html_str, fallback=1002):
    m = re.search(r"z-index\s*:\s*(\d+)", html_str or "", re.I)
    return int(m.group(1)) if m else fallback


def should_exclude(path, root, extra_excludes=()):
    rel = os.path.relpath(path, root).replace("\\", "/")
    parts_low = [p.lower() for p in rel.split("/")]
    ex_set = set(DEFAULT_EXCLUDES) | {e.lower() for e in extra_excludes}
    for part in parts_low[:-1]:
        if part in ex_set:
            return True
    fn = os.path.basename(path)
    if fn.startswith("_qa_") or fn.lower().endswith("- redesigned.unl"):
        return True
    return False


def config_os_hint(cfg_text):
    t = cfg_text or ""
    if re.search(r"(?im)^\s*(?:switchname |feature nv overlay|feature vn-segment|interface nve|evpn\s*$)", t):
        return "nxos"
    if re.search(r"(?im)^\s*(?:ipv4 address |commit\s*$|router isis .* address-family ipv4)", t):
        return "xr"
    if re.search(r"(?im)^\s*(?:nameif |security-level |failover lan unit)", t):
        return "asa"
    if re.search(r"(?im)^\s*(?:set pcname |^ip \d+\.\d+\.\d+\.\d+ )", t):
        return "vpcs"
    if re.search(r"(?im)^\s*(?:set system host-name |set interfaces \S+ unit )", t):
        return "junos"
    if re.search(r"(?im)^\s*(?:config system interface|config router bgp)", t):
        return "fortinet"
    if re.search(r"(?im)^\s*(?:set network interface |set deviceconfig system hostname)", t):
        return "panos"
    if re.search(r"(?im)^\s*(?:ip addr(?:ess)? add |auto (?:eth|ens)|iface (?:eth|ens)|systemctl |vtysh)", t):
        return "linux"
    if re.search(r"(?im)^\s*(?:switchport |spanning-tree |channel-group |line vty 0 4|interface GigabitEthernet|interface FastEthernet|interface Ethernet\d+/\d+|ip routing)", t):
        return "ios"
    if re.search(r"(?im)^\s*hostname \S+", t):
        return "generic"
    return "empty"


def score_config_candidate(cfg_text, template):
    t = (cfg_text or "").strip()
    if not t:
        return -1
    hint = config_os_hint(t)
    tpl = (template or "").lower()
    score = len(re.findall(r"(?im)^\s*(?:interface |ip address |ipv4 address |ip addr |ip \d|switchport |router |set interfaces )", t)) * 10
    score += min(len(t), 4000) // 40
    # Prefer clean #cloud-config starting at line 1 over converter-corrupted "hostname X\n#cloud-config"
    if t.startswith("#cloud-config"):
        score += 200
    elif "#cloud-config" in t:
        score -= 200
    # Prefer sanitized PNetLab startup configs (!\nhostname + no enable secret / no service password-encryption)
    if re.search(r"(?im)^no enable secret", t) or re.search(r"(?im)^no service password-encryption", t):
        score += 35
    if tpl in IOS_TEMPLATES and hint == "ios":
        score += 50
    elif tpl in NXOS_TEMPLATES and hint == "nxos":
        score += 50
    elif tpl in XR_TEMPLATES and hint == "xr":
        score += 50
    elif tpl in ASA_TEMPLATES and hint == "asa":
        score += 50
    elif tpl in LINUX_TEMPLATES and hint == "linux":
        score += 50
    elif tpl in VPCS_TEMPLATES and hint == "vpcs":
        score += 50
    elif tpl in JUNOS_TEMPLATES and hint == "junos":
        score += 50
    elif tpl in FGT_TEMPLATES and hint == "fortinet":
        score += 50
    elif tpl in PAN_TEMPLATES and hint == "panos":
        score += 50
    # Bonus if vios/viosl2 config actually uses GigabitEthernet (not stale Ethernet0/0 - 3)
    if tpl in ("vios", "viosl2") and re.search(r"(?im)^interface GigabitEthernet\d+/\d+", t):
        score += 25
    return score


def parse_node_config(node_id, node_name, template, image, cfg_text):
    """Multi-vendor deterministic parser returning normalized node model dict."""
    info = {
        "id": str(node_id),
        "node_name": node_name or f"Node-{node_id}",
        "hostname": "",
        "template": (template or "").lower(),
        "image": image or "",
        "os_hint": config_os_hint(cfg_text),
        "interfaces": {},
        "loopbacks": [],
        "gateway": "",
        "ospf_areas": set(),
        "ospf_rid": "",
        "bgp_asn": "",
        "bgp_rr": False,
        "bgp_evpn": False,
        "eigrp_as": set(),
        "isis_nets": set(),
        "vtep": "",
        "vnis": set(),
        "anycast_gw": [],
        "stp_root_vlans": set(),
        "stp_prio": {},
        "ha_role": "",
        "services": [],
        "has_ip": False,
    }
    text = cfg_text or ""
    if not text.strip():
        return info

    for pat in (
        r"(?im)^\s*hostname\s+([^\s;]+)",
        r"(?im)^\s*switchname\s+([^\s;]+)",
        r"(?im)^\s*set system host-name\s+([^\s;]+)",
        r"(?im)^\s*set deviceconfig system hostname\s+([^\s;]+)",
        r"(?im)^\s*set pcname\s+([^\s;]+)",
        r"(?im)^\s*host-name\s+([^\s;]+)",
    ):
        mh = re.search(pat, text)
        if mh:
            info["hostname"] = mh.group(1).strip('"')
            break

    # VPCS
    mvp = re.search(r"(?im)^\s*ip\s+(\d+\.\d+\.\d+\.\d+)(?:/(\d{1,2}))?(?:\s+(\d+\.\d+\.\d+\.\d+))?(?:\s+(\d{1,2}))?", text)
    if info["template"] in VPCS_TEMPLATES or info["os_hint"] == "vpcs":
        if mvp:
            ip = mvp.group(1)
            cidr = int(mvp.group(2) or mvp.group(4) or 24)
            gw = mvp.group(3) or ""
            info["interfaces"]["eth0"] = {"name": "eth0", "ipv4": ip, "cidr": cidr}
            if gw:
                info["gateway"] = gw
            info["has_ip"] = True
        return info

    # Linux / NetDevOps / FRR
    if info["template"] in LINUX_TEMPLATES or info["os_hint"] == "linux":
        for m in re.finditer(r"(?im)(?:ip\s+addr(?:ess)?\s+add\s+|inet\s+)(\d+\.\d+\.\d+\.\d+)/(\d{1,2})(?:.*?dev\s+(\S+))?", text):
            ip, cidr, dev = m.group(1), int(m.group(2)), (m.group(3) or "eth0")
            if ip.startswith("127."):
                continue
            info["interfaces"][dev] = {"name": dev, "ipv4": ip, "cidr": cidr}
            info["has_ip"] = True
        cur_iface = None
        for line in text.splitlines():
            mi = re.match(r"^\s*iface\s+(\S+)\s+inet\s+(\S+)", line)
            if mi:
                cur_iface = None if mi.group(1) == "lo" else mi.group(1)
                continue
            if cur_iface:
                ma = re.match(r"^\s*address\s+(\d+\.\d+\.\d+\.\d+)(?:/(\d{1,2}))?", line)
                if ma:
                    info["interfaces"].setdefault(cur_iface, {"name": cur_iface})["ipv4"] = ma.group(1)
                    if ma.group(2):
                        info["interfaces"][cur_iface]["cidr"] = int(ma.group(2))
                    info["has_ip"] = True
                mm = re.match(r"^\s*netmask\s+(\d+\.\d+\.\d+\.\d+)", line)
                if mm:
                    c = mask_to_cidr(mm.group(1))
                    if c is not None:
                        info["interfaces"].setdefault(cur_iface, {"name": cur_iface})["cidr"] = c
                mg = re.match(r"^\s*gateway\s+(\d+\.\d+\.\d+\.\d+)", line)
                if mg:
                    info["gateway"] = mg.group(1)
        mgw = re.search(r"(?im)ip\s+route\s+(?:add\s+|replace\s+)?default\s+via\s+(\d+\.\d+\.\d+\.\d+)", text)
        if mgw:
            info["gateway"] = mgw.group(1)
        for svc in ("ansible", "gitea", "vscode", "code-server", "webhook", "flask", "fastapi", "nginx", "docker", "terraform", "netbox", "grafana", "prometheus", "ise", "radius"):
            if re.search(rf"\b{svc}\b", text, re.I):
                info["services"].append(svc)

    # IOS / IOS-XE / IOSv / IOSvL2 / NX-OS / IOS-XR / ASA
    cur_if = None
    cur_sec = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.strip().startswith("!"):
            if line.strip() == "!":
                cur_if = None
                cur_sec = None
            continue
        mgw = re.match(r"^\s*(?:ip default-gateway|ip route 0\.0\.0\.0 0\.0\.0\.0)\s+(\d+\.\d+\.\d+\.\d+)", line, re.I)
        if mgw and not info["gateway"]:
            info["gateway"] = mgw.group(1)
        mstp = re.match(r"^\s*spanning-tree vlan\s+([\d,\-]+)\s+root\s+(primary|secondary)", line, re.I)
        if mstp:
            info["stp_root_vlans"].add(f"V{mstp.group(1)}:{mstp.group(2)[:4]}")
        mstpp = re.match(r"^\s*spanning-tree vlan\s+([\d,\-]+)\s+priority\s+(\d+)", line, re.I)
        if mstpp:
            info["stp_prio"][mstpp.group(1)] = int(mstpp.group(2))
        mfo = re.match(r"^\s*failover lan unit\s+(primary|secondary)", line, re.I)
        if mfo:
            info["ha_role"] = f"HA {mfo.group(1).title()}"
        mbgp = re.match(r"^\s*router bgp\s+(\d+)", line, re.I)
        if mbgp:
            info["bgp_asn"] = mbgp.group(1)
            cur_if, cur_sec = None, "bgp"
            continue
        mospf = re.match(r"^\s*router ospf(?:v3)?\s+(\S+)", line, re.I)
        if mospf:
            cur_if, cur_sec = None, "ospf"
            continue
        meigrp = re.match(r"^\s*router eigrp\s+(\S+)", line, re.I)
        if meigrp:
            info["eigrp_as"].add(meigrp.group(1))
            cur_if, cur_sec = None, "eigrp"
            continue
        if re.match(r"^\s*router isis(?:\s+\S+)?", line, re.I):
            cur_if, cur_sec = None, "isis"
            continue

        if cur_sec == "bgp":
            if re.search(r"route-reflector-client", line, re.I):
                info["bgp_rr"] = True
            if re.search(r"l2vpn evpn", line, re.I):
                info["bgp_evpn"] = True
            mrid = re.search(r"router-id\s+(\d+\.\d+\.\d+\.\d+)", line, re.I)
            if mrid and not info["ospf_rid"]:
                info["ospf_rid"] = mrid.group(1)
        elif cur_sec == "ospf":
            mrid = re.search(r"router-id\s+(\d+\.\d+\.\d+\.\d+)", line, re.I)
            if mrid:
                info["ospf_rid"] = mrid.group(1)
            ma = re.search(r"\barea\s+(\d+(?:\.\d+\.\d+\.\d+)?)\b", line, re.I)
            if ma:
                info["ospf_areas"].add(ma.group(1))
        elif cur_sec == "isis":
            mnet = re.search(r"\bnet\s+([0-9a-fA-F.]+)", line, re.I)
            if mnet:
                info["isis_nets"].add(mnet.group(1))

        mif = re.match(r"^\s*interface\s+(\S+)", line, re.I)
        if mif:
            raw_if = mif.group(1)
            if raw_if.lower() == "range":
                cur_if, cur_sec = None, None
                continue
            cur_if = short_if(raw_if)
            info["interfaces"].setdefault(cur_if, {"name": raw_if, "short": cur_if})
            cur_sec = "iface"
            continue

        if cur_if and cur_sec == "iface":
            entry = info["interfaces"][cur_if]
            mip_cidr = re.match(r"^\s*ipv?4?\s+address\s+(\d+\.\d+\.\d+\.\d+)/(\d{1,2})", line, re.I)
            mip_mask = re.match(r"^\s*ip\s+address\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)(?:\s+(secondary))?", line, re.I)
            if mip_cidr:
                entry["ipv4"] = mip_cidr.group(1)
                entry["cidr"] = int(mip_cidr.group(2))
                info["has_ip"] = True
            elif mip_mask:
                ip, cidr = mip_mask.group(1), mask_to_cidr(mip_mask.group(2))
                if mip_mask.group(3):
                    entry.setdefault("secondary", []).append(f"{ip}/{cidr}")
                else:
                    entry["ipv4"] = ip
                    entry["cidr"] = cidr
                info["has_ip"] = True
            elif re.match(r"^\s*ip\s+address\s+dhcp\b", line, re.I):
                entry["ipv4"] = "DHCP"
                info["has_ip"] = True
            mip6 = re.match(r"^\s*ipv6\s+address\s+([0-9a-fA-F:]+/\d{1,3})", line, re.I)
            if mip6:
                entry["ipv6"] = mip6.group(1)
                info["has_ip"] = True
            mvrf = re.match(r"^\s*(?:ip\s+vrf\s+forwarding|vrf\s+(?:forwarding|member))\s+(\S+)", line, re.I)
            if mvrf:
                entry["vrf"] = mvrf.group(1)
            mni = re.match(r"^\s*nameif\s+(\S+)", line, re.I)
            if mni:
                entry["nameif"] = mni.group(1)
            msl = re.match(r"^\s*security-level\s+(\d+)", line, re.I)
            if msl:
                entry["sec_lvl"] = msl.group(1)
            mhsrp = re.match(r"^\s*(?:standby|vrrp)\s+\d+\s+ip\s+(\d+\.\d+\.\d+\.\d+)", line, re.I)
            if mhsrp:
                entry["hsrp"] = mhsrp.group(1)
            mospf_if = re.match(r"^\s*ip\s+(?:router\s+)?ospf\s+\S+\s+area\s+(\d+(?:\.\d+\.\d+\.\d+)?)", line, re.I)
            if mospf_if:
                info["ospf_areas"].add(mospf_if.group(1))
            mmod = re.match(r"^\s*switchport\s+mode\s+(trunk|access)", line, re.I)
            if mmod:
                entry["mode"] = mmod.group(1).lower()
            macc = re.match(r"^\s*switchport\s+access\s+vlan\s+(\d+)", line, re.I)
            if macc:
                entry["access_vlan"] = macc.group(1)
            mall = re.match(r"^\s*switchport\s+trunk\s+allowed\s+vlan\s+(?:add\s+)?([\d,\-]+)", line, re.I)
            if mall:
                entry["trunk_vlans"] = mall.group(1)
            mnat = re.match(r"^\s*switchport\s+trunk\s+native\s+vlan\s+(\d+)", line, re.I)
            if mnat:
                entry["native_vlan"] = mnat.group(1)
            mcg = re.match(r"^\s*channel-group\s+(\d+)\s+mode\s+(\S+)", line, re.I)
            if mcg:
                entry["po"] = f"Po{mcg.group(1)}({mcg.group(2)})"
            if re.search(r"fabric\s+forwarding\s+mode\s+anycast-gateway", line, re.I) and entry.get("ipv4"):
                info["anycast_gw"].append(f"{entry['ipv4']}/{entry.get('cidr', 24)}")
            mnve = re.match(r"^\s*source-interface\s+(\S+)", line, re.I)
            if cur_if.lower().startswith("nve") and mnve:
                info["vtep"] = short_if(mnve.group(1))
            mvni = re.match(r"^\s*member\s+vni\s+(\d+)", line, re.I)
            if mvni:
                info["vnis"].add(mvni.group(1))

    if not info["has_ip"]:
        for m in re.finditer(r"(?im)set\s+interfaces\s+(\S+).*?address\s+(\d+\.\d+\.\d+\.\d+/\d{1,2})", text):
            ip, cidr = m.group(2).split("/")
            info["interfaces"][m.group(1)] = {"name": m.group(1), "ipv4": ip, "cidr": int(cidr)}
            info["has_ip"] = True
        for m in re.finditer(r"(?im)set\s+ip\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+\.\d+\.\d+\.\d+)", text):
            ip, cidr = m.group(1), mask_to_cidr(m.group(2))
            if cidr is not None:
                info["interfaces"].setdefault(f"port{len(info['interfaces'])+1}", {"name": f"port{len(info['interfaces'])+1}", "ipv4": ip, "cidr": cidr})
                info["has_ip"] = True

    for k, v in info["interfaces"].items():
        if k.lower().startswith("lo") and v.get("ipv4"):
            info["loopbacks"].append((k, f"{v['ipv4']}/{v.get('cidr', 32)}"))
    if info["vtep"] in info["interfaces"] and info["interfaces"][info["vtep"]].get("ipv4"):
        v = info["interfaces"][info["vtep"]]
        info["vtep"] = f"{v['ipv4']}/{v.get('cidr', 32)}"

    return info


def _assigned_iface_ips(node_id, template, cfg_text):
    """Compare ONLY assigned interface IPs (not wildcard masks, ACLs, static routes, or neighbors)."""
    inf = parse_node_config(node_id, "", template, "", cfg_text)
    return {
        f"{k}={v['ipv4']}"
        for k, v in inf["interfaces"].items()
        if v.get("ipv4") and v["ipv4"] != "DHCP"
    }


def deduplicate_configs(root, nodes_by_id):
    """Return (chosen_cfg_by_id, dup_count, conflicts_list) using interface-IP comparison."""
    buckets = defaultdict(list)
    for ce in root.findall(".//configs/config"):
        cid = (ce.get("id") or "").strip()
        if not cid:
            continue
        _, txt = decode_data(ce.text)
        buckets[cid].append(txt.strip())
    for nid, nd in nodes_by_id.items():
        if nid not in buckets:
            cd = (nd.get("config_data") or "").strip()
            if cd:
                _, txt = decode_data(cd)
                if txt.strip():
                    buckets[nid].append(txt.strip())

    chosen = {}
    dup_count = 0
    conflicts = []
    for cid, items in buckets.items():
        unique = []
        seen_norm = set()
        for it in items:
            norm = re.sub(r"\s+", " ", it).strip()
            if norm and norm not in seen_norm:
                seen_norm.add(norm)
                unique.append(it)
        if len(items) > 1:
            dup_count += len(items) - 1
        if not unique:
            continue
        if len(unique) == 1:
            chosen[cid] = unique[0]
            continue
        tpl = nodes_by_id[cid].get("template", "") if cid in nodes_by_id else ""
        scored = sorted(((score_config_candidate(u, tpl), u) for u in unique), key=lambda x: -x[0])
        chosen[cid] = scored[0][1]
        # True conflict ONLY if same interface name carries conflicting IPv4 addresses across top 2 blocks
        m0 = dict(x.split("=", 1) for x in _assigned_iface_ips(cid, tpl, scored[0][1]))
        m1 = dict(x.split("=", 1) for x in _assigned_iface_ips(cid, tpl, scored[1][1]))
        diffs = [f"{k}:{m0[k]}!={m1[k]}" for k in set(m0) & set(m1) if m0[k] != m1[k]]
        if diffs:
            conflicts.append((cid, len(unique), sorted(diffs)[:3], []))
    return chosen, dup_count, conflicts


def build_node_role(info):
    tags = []
    if info["ha_role"]:
        tags.append(info["ha_role"])
    if info["bgp_asn"]:
        b = f"AS{info['bgp_asn']}"
        if info["bgp_evpn"]:
            b += " EVPN"
        if info["bgp_rr"]:
            b += " RR"
        tags.append(b)
    if info["ospf_areas"]:
        ar = ",".join(sorted(info["ospf_areas"])[:3])
        tags.append(f"OSPF A{ar}")
    if info["eigrp_as"]:
        tags.append("EIGRP " + ",".join(sorted(info["eigrp_as"])[:2]))
    if info["isis_nets"]:
        tags.append("IS-IS")
    if info["vnis"]:
        tags.append(f"VTEP ({len(info['vnis'])} VNIs)")
    if info["stp_root_vlans"]:
        tags.append("STP Root " + ",".join(sorted(info["stp_root_vlans"])[:2]))
    if not tags:
        has_l3 = any(v.get("ipv4") and not k.lower().startswith("vl") for k, v in info["interfaces"].items())
        has_l2 = any(v.get("mode") in ("trunk", "access") for v in info["interfaces"].values())
        if info["template"] in VPCS_TEMPLATES:
            tags.append("Host / PC")
        elif info["template"] in LINUX_TEMPLATES:
            tags.append("Linux" + (f" ({','.join(info['services'][:2])})" if info["services"] else " Host"))
        elif has_l2 and not has_l3:
            tags.append("L2 Switch")
        elif info["template"] in ASA_TEMPLATES:
            tags.append("Firewall")
        elif info["template"] in FGT_TEMPLATES:
            tags.append("FortiGate")
        elif info["template"] in PAN_TEMPLATES:
            tags.append("Palo Alto FW")
        elif info["template"] in F5_TEMPLATES:
            tags.append("BIG-IP LTM")
        elif info["template"] in CP_TEMPLATES:
            tags.append("Check Point GW")
        elif info["template"] in NXOS_TEMPLATES:
            tags.append("NX-OS")
    return " | ".join(tags[:3])


def xml_hygiene_violations(html_str):
    v = []
    if "<svg" in (html_str or "").lower():
        v.append("contains <svg>")
    if BAD_NAMED_ENTITY_RE.search(html_str or ""):
        v.append("named HTML entity")
    if UNCLOSED_BR_RE.search(html_str or ""):
        v.append("unclosed <br>")
    return v


def build_node_card_html(tid, tname, top, left, z_idx, info, accent="#38bdf8"):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    title = info["hostname"] or info["node_name"]
    role = build_node_role(info)
    lines = []
    for lo_k, lo_ip in info["loopbacks"][:2]:
        lines.append(f"{lo_k}: {lo_ip}")
    if info["vtep"] and "/" in info["vtep"]:
        lines.append(f"VTEP: {info['vtep']}")
    ip_ifs, l2_ifs = [], []
    for sk, iv in sorted(info["interfaces"].items()):
        if sk.lower().startswith("lo"):
            continue
        if iv.get("ipv4"):
            lbl = sk + (f"({iv['nameif']})" if iv.get("nameif") else "")
            cidr_s = f"/{iv['cidr']}" if iv.get("cidr") is not None and iv["ipv4"] != "DHCP" else ""
            suf = f" [VRF:{iv['vrf']}]" if iv.get("vrf") else ""
            if iv.get("hsrp"):
                suf += f" VIP:{iv['hsrp']}"
            ip_ifs.append(f"{lbl}: {iv['ipv4']}{cidr_s}{suf}")
        elif iv.get("mode") == "trunk":
            tv = iv.get("trunk_vlans") or "all"
            po = f" {iv['po']}" if iv.get("po") else ""
            l2_ifs.append(f"{sk}: Trunk V{tv}{po}")
        elif iv.get("mode") == "access" and iv.get("access_vlan"):
            l2_ifs.append(f"{sk}: Access V{iv['access_vlan']}")
    lines.extend(ip_ifs[:6])
    if len(ip_ifs) < 3:
        lines.extend(l2_ifs[:4])
    if info["gateway"]:
        lines.append(f"GW: {info['gateway']}")
    if info["anycast_gw"]:
        lines.append("Anycast GW: " + ", ".join(info["anycast_gw"][:2]))
    if not lines:
        lines.append(role or "L2 / Mgmt Pending")

    role_html = ""
    if role and lines != [role]:
        role_html = (
            f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; '
            f'margin:0 0 2px 0; line-height:1.2; white-space:nowrap;">{html_mod.escape(role, quote=False)}</div>'
        )
    body_lines = "".join(
        f'<div style="color:#cbd5e1; font-family:{MONO_FONT}; font-size:10px; '
        f'margin:1px 0; line-height:1.25; white-space:nowrap;">{html_mod.escape(ln, quote=False)}</div>'
        for ln in lines[:8]
    )
    return (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:#182232; border:1px solid {accent}; border-radius:8px; '
        f'padding:6px 10px; box-shadow:0 4px 6px -1px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; '
        f'margin:0 0 2px 0; line-height:1.25; white-space:nowrap;">{html_mod.escape(title, quote=False)}</div>'
        f'{role_html}{body_lines}</div></div>'
    )


def build_link_badge_html(tid, tname, top, left, z_idx, ep_a, ep_b, detail_line):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    hdr_ascii = html_mod.escape(f"{ep_a} <-> {ep_b}", quote=False)
    det_html = html_mod.escape(detail_line, quote=False)
    return (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:rgba(15, 23, 42, 0.92); border:1px solid #334155; border-radius:6px; '
        f'padding:3px 7px; box-shadow:0 2px 6px rgba(0, 0, 0, 0.45); text-align:center; box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{MONO_FONT}; font-size:9px; font-weight:700; '
        f'margin:0; line-height:1.2; white-space:nowrap;">{hdr_ascii}</div>'
        f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; '
        f'margin:1px 0 0 0; line-height:1.2; white-space:nowrap;">{det_html}</div>'
        f'</div></div>'
    )


def build_summary_card_html(tid, top, left, z_idx, node_infos):
    esc_id = html_mod.escape(str(tid), quote=True)
    rows = []
    for info in sorted(node_infos, key=lambda x: int(x["id"]) if x["id"].isdigit() else 9999):
        hn = info["hostname"] or info["node_name"]
        role = build_node_role(info) or info["template"]
        lo = info["loopbacks"][0][1] if info["loopbacks"] else (info["vtep"] or "-")
        first_ip = next(
            (f"{k}:{v['ipv4']}/{v.get('cidr', '')}".rstrip("/") for k, v in sorted(info["interfaces"].items())
             if not k.lower().startswith("lo") and v.get("ipv4")),
            info["gateway"] or "-",
        )
        rows.append(
            f'<tr>'
            f'<td style="padding:2px 8px; color:#38bdf8; font-weight:700; border-bottom:1px solid #1e293b;">{html_mod.escape(hn, quote=False)}</td>'
            f'<td style="padding:2px 8px; color:#cbd5e1; border-bottom:1px solid #1e293b;">{html_mod.escape(role, quote=False)}</td>'
            f'<td style="padding:2px 8px; color:#e2e8f0; border-bottom:1px solid #1e293b;">{html_mod.escape(lo, quote=False)}</td>'
            f'<td style="padding:2px 8px; color:#94a3b8; border-bottom:1px solid #1e293b;">{html_mod.escape(first_ip, quote=False)}</td>'
            f'</tr>'
        )
    return (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="card_addressing_summary" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:rgba(15, 23, 42, 0.95); border:1px solid #38bdf8; border-radius:8px; '
        f'padding:8px 12px; box-shadow:0 4px 12px rgba(0, 0, 0, 0.55); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; '
        f'letter-spacing:1px; margin:0 0 4px 0;">ADDRESSING SUMMARY</div>'
        f'<table style="border-collapse:collapse; font-family:{MONO_FONT}; font-size:9px; white-space:nowrap;">'
        f'<tr>'
        f'<th style="text-align:left; padding:2px 8px; color:#94a3b8; border-bottom:1px solid #334155;">Node</th>'
        f'<th style="text-align:left; padding:2px 8px; color:#94a3b8; border-bottom:1px solid #334155;">Role</th>'
        f'<th style="text-align:left; padding:2px 8px; color:#94a3b8; border-bottom:1px solid #334155;">Lo0 / VTEP</th>'
        f'<th style="text-align:left; padding:2px 8px; color:#94a3b8; border-bottom:1px solid #334155;">Primary Interface</th>'
        f'</tr>'
        f'{"".join(rows)}</table></div></div>'
    )


def estimate_node_card_width(info):
    title = info["hostname"] or info["node_name"]
    role = build_node_role(info)
    lines = [title, role]
    for lo_k, lo_ip in info["loopbacks"][:2]:
        lines.append(f"{lo_k}: {lo_ip}")
    if info["vtep"] and "/" in info["vtep"]:
        lines.append(f"VTEP: {info['vtep']}")
    for sk, iv in sorted(info["interfaces"].items()):
        if not sk.lower().startswith("lo") and iv.get("ipv4"):
            lines.append(f"{sk}: {iv['ipv4']}/{iv.get('cidr', 24)}")
    if info["anycast_gw"]:
        lines.append("Anycast GW: " + ", ".join(info["anycast_gw"][:2]))
    if info["gateway"]:
        lines.append(f"GW: {info['gateway']}")
    max_len = max((len(x) for x in lines if x), default=16)
    return int(round(max(135, min(320, max_len * 6.4 + 28))))


def resolve_links(root, parsed_nodes, nodes_by_id):
    net_map = defaultdict(list)
    for nd in root.findall(".//node"):
        nid = str(nd.get("id") or "")
        info = parsed_nodes.get(nid)
        for iface in nd.findall("interface"):
            net_id = (iface.get("network_id") or "").strip()
            iname = (iface.get("name") or "").strip()
            iid = (iface.get("id") or "").strip()
            if not net_id:
                continue
            sk = short_if(iname)
            # Reconcile non-standard names like vios "Gi1" vs config "Gi0/0" or "eth0" on vios!
            tpl = (nd.get("template") or "").lower()
            real_if_label = sk or iname
            iv = info["interfaces"].get(sk, {}) if info else {}
            if not iv and info:
                for k, v in info["interfaces"].items():
                    if k.lower() == sk.lower() or v.get("name", "").lower() == iname.lower():
                        iv = v
                        real_if_label = short_if(v.get("name", k))
                        break
            if not iv and info and tpl in ("vios", "viosl2") and iid.isdigit():
                # Fallback by slot id (0 -> Gi0/0, 1 -> Gi0/1, ...)
                cand_k = f"Gi0/{iid}"
                if cand_k in info["interfaces"]:
                    iv = info["interfaces"][cand_k]
                    real_if_label = cand_k
            net_map[net_id].append((nid, iname, real_if_label, iv))

    links = {}
    for net_id, eps in net_map.items():
        if len(eps) != 2:
            continue
        (n1, _if1, s1, d1), (n2, _if2, s2, d2) = eps
        nd1 = nodes_by_id.get(n1)
        nd2 = nodes_by_id.get(n2)
        x1 = int(round(float(nd1.get("left") or 0))) if nd1 is not None else 0
        y1 = int(round(float(nd1.get("top") or 0))) if nd1 is not None else 0
        x2 = int(round(float(nd2.get("left") or 0))) if nd2 is not None else 0
        y2 = int(round(float(nd2.get("top") or 0))) if nd2 is not None else 0
        mid_x, mid_y = (x1 + x2) // 2 - 42, (y1 + y2) // 2 - 14
        if d1.get("ipv4") and d2.get("ipv4") and d1["ipv4"] != "DHCP" and d2["ipv4"] != "DHCP":
            try:
                c1 = d1.get("cidr") if d1.get("cidr") is not None else 24
                net = ipaddress.IPv4Network(f"{d1['ipv4']}/{c1}", strict=False)
                o1, o2 = d1["ipv4"].split(".")[-1], d2["ipv4"].split(".")[-1]
                detail = f"{net} (.{o1} <-> .{o2})"
            except Exception:
                detail = f"{d1['ipv4']} <-> {d2['ipv4']}"
        elif d1.get("mode") == "trunk" or d2.get("mode") == "trunk":
            tv = d1.get("trunk_vlans") or d2.get("trunk_vlans") or "all"
            po = d1.get("po") or d2.get("po") or ""
            detail = f"Trunk V{tv}" + (f" {po}" if po else "")
        elif d1.get("mode") == "access" or d2.get("mode") == "access":
            av = d1.get("access_vlan") or d2.get("access_vlan") or "?"
            detail = f"Access VLAN {av}"
        elif d1.get("ipv4") or d2.get("ipv4"):
            ip_s = d1.get("ipv4") or d2.get("ipv4")
            cd_s = d1.get("cidr") if d1.get("ipv4") else d2.get("cidr")
            detail = f"{ip_s}/{cd_s}" if cd_s is not None and ip_s != "DHCP" else str(ip_s)
        else:
            detail = "L2 Transit (no IP)"
        links[str(net_id)] = {
            "net_id": str(net_id), "n1": n1, "if1": s1, "n2": n2, "if2": s2,
            "mid_x": mid_x, "mid_y": mid_y, "detail": detail,
        }
    # Stagger any transit badges that share nearly identical midpoints (e.g., Spine-Leaf crossing diagonals!)
    placed = []
    for net_id in sorted(links.keys(), key=lambda x: int(x) if x.isdigit() else 9999):
        li = links[net_id]
        mx, my = li["mid_x"], li["mid_y"]
        collisions = [p for p in placed if abs(p[0] - mx) < 110 and abs(p[1] - my) < 38]
        if collisions:
            idx = len(collisions)
            offset_x = 115 if idx % 2 == 1 else -115
            offset_y = -26 if idx % 2 == 1 else 26
            # Also shift first colliding badge opposite direction for balanced symmetry
            if idx == 1:
                for p in placed:
                    if abs(p[0] - mx) < 110 and abs(p[1] - my) < 38:
                        p_id = p[2]
                        links[p_id]["mid_x"] -= 95
                        links[p_id]["mid_y"] -= 24
                mx += 95
                my += 24
            else:
                mx += offset_x
                my += offset_y
        li["mid_x"], li["mid_y"] = mx, my
        placed.append((mx, my, net_id))
    return links


def build_lab006_nxos_configs():
    """Complete Option 2A VXLAN EVPN Spine-Leaf NX-OSv9k startup configs."""
    return {
        "1": """!
hostname Spine-1
!
feature ospf
feature bgp
feature nv overlay
nv overlay evpn
!
no ip domain-lookup
!
line console
  exec-timeout 0
!
interface loopback0
  description ROUTER-ID
  ip address 10.255.0.1/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-LEAF-1-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.13.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Ethernet1/2
  description TO-LEAF-2-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.14.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
router ospf UNDERLAY
  router-id 10.255.0.1
!
router bgp 65000
  router-id 10.255.0.1
  address-family l2vpn evpn
    retain route-target all
  neighbor 10.255.0.11
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
      route-reflector-client
  neighbor 10.255.0.12
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
      route-reflector-client
""",
        "2": """!
hostname Spine-2
!
feature ospf
feature bgp
feature nv overlay
nv overlay evpn
!
no ip domain-lookup
!
line console
  exec-timeout 0
!
interface loopback0
  description ROUTER-ID
  ip address 10.255.0.2/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-LEAF-1-ETH1/2
  no switchport
  mtu 9216
  ip address 10.0.23.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Ethernet1/2
  description TO-LEAF-2-ETH1/2
  no switchport
  mtu 9216
  ip address 10.0.24.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
router ospf UNDERLAY
  router-id 10.255.0.2
!
router bgp 65000
  router-id 10.255.0.2
  address-family l2vpn evpn
    retain route-target all
  neighbor 10.255.0.11
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
      route-reflector-client
  neighbor 10.255.0.12
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
      route-reflector-client
""",
        "3": """!
hostname Leaf-1
!
feature ospf
feature bgp
feature interface-vlan
feature vn-segment-vlan-based
feature nv overlay
nv overlay evpn
!
fabric forwarding anycast-gateway-mac 0000.2222.3333
no ip domain-lookup
!
line console
  exec-timeout 0
!
vlan 10
  name TENANT-A-V10
  vn-segment 10010
vlan 20
  name TENANT-A-V20
  vn-segment 10020
!
interface loopback0
  description ROUTER-ID
  ip address 10.255.0.11/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface loopback1
  description VTEP-NVE1
  ip address 10.255.1.11/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-SPINE-1-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.13.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Ethernet1/2
  description TO-SPINE-2-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.23.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Vlan10
  no shutdown
  ip address 172.16.10.1/24
  fabric forwarding mode anycast-gateway
!
interface Vlan20
  no shutdown
  ip address 172.16.20.1/24
  fabric forwarding mode anycast-gateway
!
interface nve1
  no shutdown
  host-reachability protocol bgp
  source-interface loopback1
  member vni 10010
    ingress-replication protocol bgp
  member vni 10020
    ingress-replication protocol bgp
!
router ospf UNDERLAY
  router-id 10.255.0.11
!
router bgp 65000
  router-id 10.255.0.11
  neighbor 10.255.0.1
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
  neighbor 10.255.0.2
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
!
evpn
  vni 10010 l2
    rd auto
    route-target import auto
    route-target export auto
  vni 10020 l2
    rd auto
    route-target import auto
    route-target export auto
""",
        "4": """!
hostname Leaf-2
!
feature ospf
feature bgp
feature interface-vlan
feature vn-segment-vlan-based
feature nv overlay
nv overlay evpn
!
fabric forwarding anycast-gateway-mac 0000.2222.3333
no ip domain-lookup
!
line console
  exec-timeout 0
!
vlan 10
  name TENANT-A-V10
  vn-segment 10010
vlan 20
  name TENANT-A-V20
  vn-segment 10020
!
interface loopback0
  description ROUTER-ID
  ip address 10.255.0.12/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface loopback1
  description VTEP-NVE1
  ip address 10.255.1.12/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-SPINE-1-ETH1/2
  no switchport
  mtu 9216
  ip address 10.0.14.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Ethernet1/2
  description TO-SPINE-2-ETH1/2
  no switchport
  mtu 9216
  ip address 10.0.24.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Vlan10
  no shutdown
  ip address 172.16.10.1/24
  fabric forwarding mode anycast-gateway
!
interface Vlan20
  no shutdown
  ip address 172.16.20.1/24
  fabric forwarding mode anycast-gateway
!
interface nve1
  no shutdown
  host-reachability protocol bgp
  source-interface loopback1
  member vni 10010
    ingress-replication protocol bgp
  member vni 10020
    ingress-replication protocol bgp
!
router ospf UNDERLAY
  router-id 10.255.0.12
!
router bgp 65000
  router-id 10.255.0.12
  neighbor 10.255.0.1
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
  neighbor 10.255.0.2
    remote-as 65000
    update-source loopback0
    address-family l2vpn evpn
      send-community extended
!
evpn
  vni 10010 l2
    rd auto
    route-target import auto
    route-target export auto
  vni 10020 l2
    rd auto
    route-target import auto
    route-target export auto
""",
    }


def apply_enrichment(unl_path, upgrade_lab006=False, normalize_m10=False):
    """Create `<Original> - Redesigned.unl` alongside original (NEVER modifies original)."""
    base_dir = os.path.dirname(os.path.abspath(unl_path))
    stem = os.path.splitext(os.path.basename(unl_path))[0]
    if stem.lower().endswith("- redesigned"):
        raise ValueError(f"Refusing to re-redesign already redesigned lab: {unl_path}")
    out_path = os.path.join(base_dir, f"{stem} - Redesigned.unl")

    tree = ET.parse(unl_path)
    rt = tree.getroot()
    rt.set("id", str(uuid.uuid4()))
    rt.set("name", f"{stem} - Redesigned")

    nodes = rt.findall(".//node")
    nodes_by_id = {str(n.get("id") or ""): n for n in nodes}
    m10_upgraded = 0
    if normalize_m10 and not upgrade_lab006:
        for nd in nodes:
            if (nd.get("template") or "").lower() == "vios" and (nd.get("image") or "").strip() == "vios-15.9.3-M10":
                nd.set("image", "vios-15.9.3-M12")
                m10_upgraded += 1

    # Option 2A: Upgrade Lab_006 to nxosv9k-10.6.2.F with full VXLAN EVPN addressing & Eth1/1-1/2 wiring
    if upgrade_lab006:
        nx_cfgs = build_lab006_nxos_configs()
        wire_map = {
            "1": [("1", "Eth1/1", "1"), ("2", "Eth1/2", "2")],
            "2": [("1", "Eth1/1", "3"), ("2", "Eth1/2", "4")],
            "3": [("1", "Eth1/1", "1"), ("2", "Eth1/2", "3")],
            "4": [("1", "Eth1/1", "2"), ("2", "Eth1/2", "4")],
        }
        for nid, nd in nodes_by_id.items():
            if nid not in nx_cfgs:
                continue
            nd.set("type", "qemu")
            nd.set("template", "nxosv9k")
            nd.set("image", "nxosv9k-10.6.2.F")
            nd.set("cpu", "2")
            nd.set("ram", "6144")
            nd.set("ethernet", "8")
            nd.set("console", "telnet")
            nd.set("config", "1")
            nd.set("icon", "Switch-2D-DC-NX-Blue-S.svg")
            # Remove old interfaces and wire Eth1/1 & Eth1/2 cleanly
            for old_if in list(nd.findall("interface")):
                nd.remove(old_if)
            for if_id, if_name, net_id in wire_map[nid]:
                ie = ET.SubElement(nd, "interface")
                ie.set("id", if_id)
                ie.set("name", if_name)
                ie.set("type", "ethernet")
                ie.set("network_id", net_id)
                ie.set("style", "solid")
                ie.set("linkstyle", "Straight")
                ie.set("color", "")
                ie.set("curviness", "10")
                ie.set("round", "30")
        # Rebuild <configs> cleanly (strip ALL <configs> anywhere under <lab> first)
        objs = rt.find("objects")
        if objs is None:
            objs = ET.SubElement(rt, "objects")
        _remove_all_configs(rt)
        cfgs_el = ET.SubElement(objs, "configs")
        for nid in sorted(nx_cfgs.keys(), key=int):
            b64 = encode_data(nx_cfgs[nid], "b64")
            ce = ET.SubElement(cfgs_el, "config")
            ce.set("id", nid)
            ce.text = b64
            nodes_by_id[nid].set("config_data", b64)
        # Ensure direct p2p bridges visibility="0"
        for nw in rt.findall(".//network"):
            if (nw.get("type") or "").startswith("bridge"):
                nw.set("visibility", "0")
        chosen_cfgs = nx_cfgs
        dup_removed = 0
        conflicts = []
    else:
        chosen_cfgs, dup_removed, conflicts = deduplicate_configs(rt, nodes_by_id)
        # Deduplicate <configs> cleanly across ALL <lab> locations + sync config_data
        objs = rt.find("objects")
        if objs is None:
            objs = ET.SubElement(rt, "objects")
        _remove_all_configs(rt)
        if chosen_cfgs:
            cfgs_el = ET.SubElement(objs, "configs")
            for nid in sorted(chosen_cfgs.keys(), key=lambda x: int(x) if x.isdigit() else 9999):
                b64 = encode_data(chosen_cfgs[nid], "b64")
                ce = ET.SubElement(cfgs_el, "config")
                ce.set("id", nid)
                ce.text = b64
                if nid in nodes_by_id:
                    nodes_by_id[nid].set("config_data", b64)
                    nodes_by_id[nid].set("config", "1")
        # Ensure p2p bridge networks use visibility="0" and dynamic link coloring
        net_ep_cnt = Counter()
        for nd in nodes:
            for ie in nd.findall("interface"):
                nid_net = (ie.get("network_id") or "").strip()
                if nid_net:
                    net_ep_cnt[nid_net] += 1
        for nw in rt.findall(".//network"):
            if (nw.get("type") or "") == "bridge" and net_ep_cnt.get(str(nw.get("id") or ""), 0) == 2:
                nw.set("visibility", "0")
        for nd in nodes:
            tpl = (nd.get("template") or "").lower()
            for ie in nd.findall("interface"):
                if (ie.get("network_id") or "").strip():
                    if "color" in ie.attrib:
                        ie.set("color", "")
                    if tpl in HOST_TEMPLATES and not ie.get("style"):
                        ie.set("style", "dotted")

    # Parse all nodes & links
    parsed_nodes = {}
    for nid, nd in nodes_by_id.items():
        parsed_nodes[nid] = parse_node_config(
            nid, nd.get("name") or "", nd.get("template") or "", nd.get("image") or "", chosen_cfgs.get(nid, "")
        )
    links_by_net = resolve_links(rt, parsed_nodes, nodes_by_id)

    # Update textobjects cleanly with strict XML hygiene & 1:1 data-path parity
    objs = rt.find("objects")
    tos_el = objs.find("textobjects")
    if tos_el is None:
        tos_el = ET.SubElement(objs, "textobjects")

    node_by_name = {v["node_name"].lower(): k for k, v in parsed_nodes.items()}
    max_to_id = 0
    has_summary = False
    min_x, max_y = 99999, -99999
    updated_cards = 0
    updated_links = 0
    fixed_arrows = 0

    # Track bounding box across nodes + existing textobjects for clean Summary Card placement
    for nd in nodes:
        lx = int(round(float(nd.get("left") or 0)))
        ty = int(round(float(nd.get("top") or 0)))
        min_x = min(min_x, lx)
        max_y = max(max_y, ty + 90)

    seen_link_badges = set()
    dc_el = None
    dc_rect = None
    obj_el = None
    obj_pos = None
    max_card_bottom = 0
    for to in list(tos_el.findall("textobject")):
        tid_s = str(to.get("id") or "")
        if tid_s.isdigit():
            max_to_id = max(max_to_id, int(tid_s))
        if (to.get("type") or "").lower() != "text":
            continue
        tname = (to.get("name") or "").strip()
        de = to.find("data")
        if de is None:
            continue
        enc_kind, html_s = decode_data(de.text)
        t_px = parse_style_px(html_s, "top", 0)
        l_px = parse_style_px(html_s, "left", 0)
        w_px = parse_style_px(html_s, "width", 0)
        h_px = parse_style_px(html_s, "height", 60)
        z_idx = parse_z(html_s, 1002)
        if tname.lower() == "domain_container":
            dc_el = (to, de, enc_kind, html_s)
            dc_rect = (l_px, t_px, w_px, h_px)
            min_x = min(min_x, l_px)
            max_y = max(max_y, t_px + h_px)
        elif tname.lower() == "card_objectives":
            obj_el = (to, de, enc_kind, html_s)
            obj_pos = (l_px, t_px)
            max_y = max(max_y, t_px + max(h_px, 130))
        elif t_px > -50:
            max_y = max(max_y, t_px + 70)

        if tname.lower() == "card_addressing_summary" or "addressing summary" in strip_tags(html_s).lower():
            has_summary = True
            cleaned_sum = sanitize_legacy_textobject_html(html_s)
            if cleaned_sum != html_s:
                de.text = encode_data(cleaned_sum, enc_kind)
                fixed_arrows += 1
            continue

        # 1. Node IP cards (`ip_<NodeName>`) with collision-free left-card width anchoring
        if tname.lower().startswith("ip_"):
            raw_nm = tname[3:].strip().lower()
            nid = node_by_name.get(raw_nm)
            if not nid:
                for k_nm, k_id in node_by_name.items():
                    if k_nm.replace("_", "-") == raw_nm.replace("_", "-"):
                        nid = k_id
                        break
            if nid and nid in parsed_nodes:
                nd_el = nodes_by_id[nid]
                nx = int(round(float(nd_el.get("left") or 0)))
                ny = int(round(float(nd_el.get("top") or 0)))
                est_w = estimate_node_card_width(parsed_nodes[nid])
                adj_l, adj_t = l_px, t_px
                # If card sits left of node and its wider enriched box overlaps the node icon, shift left cleanly
                if l_px < nx and l_px + est_w > nx - 22:
                    adj_l = max(20, nx - est_w - 22)
                # If card sits right of node and overlaps its right edge, push right slightly
                elif l_px >= nx and l_px < nx + 72:
                    adj_l = nx + 78
                if upgrade_lab006:
                    # Keep tall Leaf cards high enough to clear objectives cleanly
                    if parsed_nodes[nid]["vnis"]:
                        adj_t = ny - 32
                    est_h = 158 if parsed_nodes[nid]["vnis"] else 86
                    max_card_bottom = max(max_card_bottom, adj_t + est_h)
                    min_x = min(min_x, adj_l)
                new_html = build_node_card_html(tid_s, tname, adj_t, adj_l, z_idx, parsed_nodes[nid])
                viols = xml_hygiene_violations(new_html)
                if viols:
                    raise ValueError(f"Generated node card failed hygiene in {stem}: {viols}")
                ET.fromstring(f"<data>{new_html}</data>")
                de.text = encode_data(new_html, enc_kind)
                updated_cards += 1
                continue

        # 2. Transit link badges (`badge_transit_<N>`)
        mb = re.match(r"^badge_transit_(\d+)$", tname, re.I)
        if mb:
            net_id = mb.group(1)
            linfo = links_by_net.get(net_id)
            if linfo:
                seen_link_badges.add(net_id)
                # Anchor cleanly on midpoint so stacked duplicate badges un-overlap!
                bx, by = linfo["mid_x"], linfo["mid_y"]
                new_html = build_link_badge_html(tid_s, tname, by, bx, z_idx, linfo["if1"], linfo["if2"], linfo["detail"])
                viols = xml_hygiene_violations(new_html)
                if viols:
                    raise ValueError(f"Generated link badge failed hygiene in {stem}: {viols}")
                ET.fromstring(f"<data>{new_html}</data>")
                de.text = encode_data(new_html, enc_kind)
                updated_links += 1
                continue

        # 3. Sanitize legacy textobjects (unclosed <br>, named entities, double-escaped arrows, stale labels)
        cleaned = sanitize_legacy_textobject_html(html_s)
        if cleaned != html_s:
            de.text = encode_data(cleaned, enc_kind)
            fixed_arrows += 1

    # Add missing link badges for Lab_006 (or if none existed for direct p2p links)
    if upgrade_lab006:
        for net_id in sorted(links_by_net.keys(), key=int):
            if net_id in seen_link_badges:
                continue
            linfo = links_by_net[net_id]
            max_to_id += 1
            tname = f"badge_transit_{net_id}"
            new_html = build_link_badge_html(max_to_id, tname, linfo["mid_y"], linfo["mid_x"], 1005, linfo["if1"], linfo["if2"], linfo["detail"])
            to_el = ET.SubElement(tos_el, "textobject")
            to_el.set("id", str(max_to_id))
            to_el.set("name", tname)
            to_el.set("type", "text")
            ET.SubElement(to_el, "data").text = encode_data(new_html, "raw")
            updated_links += 1

    # For upgraded Lab_006, expand container bottom & push objectives card below tall Leaf VXLAN cards
    if upgrade_lab006 and max_card_bottom > 0:
        if dc_el and dc_rect:
            _to, dc_de, dc_enc, dc_html = dc_el
            dl, dt, dw, dh = dc_rect
            need_h = max(dh, (max_card_bottom + 24) - dt)
            need_l = min(dl, max(10, min_x - 24))
            need_w = max(dw + (dl - need_l), dw + 120)
            outer_m = re.search(r'(<div[^>]*?\bstyle=")([^"]*)(")', dc_html)
            if outer_m:
                st_str = outer_m.group(2)
                st_str = re.sub(r"(?<![a-z-])height\s*:\s*-?\d+(?:\.\d+)?px", f"height:{need_h}px", st_str)
                st_str = re.sub(r"(?<![a-z-])left\s*:\s*-?\d+(?:\.\d+)?px", f"left:{need_l}px", st_str)
                st_str = re.sub(r"(?<![a-z-])width\s*:\s*-?\d+(?:\.\d+)?px", f"width:{need_w}px", st_str)
                dc_html2 = dc_html[:outer_m.start(2)] + st_str + dc_html[outer_m.end(2):]
                dc_de.text = encode_data(dc_html2, dc_enc)
        if obj_el and obj_pos:
            _to, ob_de, ob_enc, ob_html = obj_el
            ol, ot = obj_pos
            new_ot = max(ot, max_card_bottom + 42)
            outer_m = re.search(r'(<div[^>]*?\bstyle=")([^"]*)(")', ob_html)
            if outer_m:
                st_str = re.sub(r"(?<![a-z-])top\s*:\s*-?\d+(?:\.\d+)?px", f"top:{new_ot}px", outer_m.group(2))
                ob_html2 = ob_html[:outer_m.start(2)] + st_str + ob_html[outer_m.end(2):]
                ob_de.text = encode_data(ob_html2, ob_enc)

    # Compact Addressing Summary Card on >= 6-node labs that lack one (per user decision #3!)
    added_summary = False
    if len(nodes) >= 6 and not has_summary:
        max_to_id += 1
        sum_top = max_y + 24
        sum_left = max(40, obj_pos[0] if obj_pos else (min_x if min_x < 9999 else 80))
        sc_html = build_summary_card_html(max_to_id, sum_top, sum_left, 1002, list(parsed_nodes.values()))
        viols = xml_hygiene_violations(sc_html)
        if viols:
            raise ValueError(f"Summary card failed hygiene in {stem}: {viols}")
        ET.fromstring(f"<data>{sc_html}</data>")
        to_el = ET.SubElement(tos_el, "textobject")
        to_el.set("id", str(max_to_id))
        to_el.set("name", "card_addressing_summary")
        to_el.set("type", "text")
        ET.SubElement(to_el, "data").text = encode_data(sc_html, "raw")
        added_summary = True

    # Write `<Original> - Redesigned.unl` atomically & validate full XML parse
    xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(rt, encoding="unicode") + "\n"
    ET.fromstring(xml_out)
    tmp_path = out_path + f".tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml_out)
    try:
        st = os.stat(unl_path)
        os.chmod(tmp_path, st.st_mode & 0o777)
        if hasattr(os, "chown"):
            os.chown(tmp_path, st.st_uid, st.st_gid)
    except OSError:
        pass
    os.replace(tmp_path, out_path)
    return {
        "out_path": out_path,
        "dup_removed": dup_removed,
        "conflicts": len(conflicts),
        "conflict_detail": "; ".join(f"id={c[0]}:{c[2]}" for c in conflicts[:4]) if conflicts else "",
        "updated_cards": updated_cards,
        "updated_links": updated_links,
        "fixed_arrows": fixed_arrows,
        "added_summary": added_summary,
        "m10_upgraded": m10_upgraded,
    }


def audit_single_lab(unl_path, root_dir):
    rel = os.path.relpath(unl_path, root_dir).replace("\\", "/")
    track = rel.split("/")[0] if "/" in rel else "(root)"
    row = {
        "track": track, "rel_path": rel, "nodes": 0, "cfg_nodes_dedup": 0,
        "dup_cfg_removed": 0, "cfg_conflicts": 0, "conflict_detail": "",
        "nodes_with_ip": 0, "nodes_missing_hn": 0, "gen_node_cards": 0,
        "gen_link_cards": 0, "dbl_esc_arrows": 0, "host_r7sat_cards": 0,
        "if_mismatches": 0, "zero_ip_cards": 0, "no_cfg_ip": 0,
        "no_canvas_ip": 0, "summary_eligible": 0, "has_summary_card": 0,
        "parse_error": "", "status": "OK",
    }
    try:
        rt = ET.parse(unl_path).getroot()
    except Exception as e:
        row["parse_error"] = str(e)
        row["status"] = "PARSE_ERROR"
        return row
    nodes = rt.findall(".//node")
    nodes_by_id = {str(n.get("id") or ""): n for n in nodes}
    row["nodes"] = len(nodes)
    row["summary_eligible"] = 1 if len(nodes) >= 6 else 0
    chosen_cfgs, dup_cnt, conflicts = deduplicate_configs(rt, nodes_by_id)
    row["cfg_nodes_dedup"] = len(chosen_cfgs)
    row["dup_cfg_removed"] = dup_cnt
    row["cfg_conflicts"] = len(conflicts)
    if conflicts:
        row["conflict_detail"] = "; ".join(f"id={c[0]}:{c[2]}" for c in conflicts[:3])
    for nid, nd in nodes_by_id.items():
        info = parse_node_config(nid, nd.get("name") or "", nd.get("template") or "", nd.get("image") or "", chosen_cfgs.get(nid, ""))
        if info["has_ip"]:
            row["nodes_with_ip"] += 1
        if nid in chosen_cfgs and not info["hostname"]:
            row["nodes_missing_hn"] += 1
    if len(nodes) > 0 and row["nodes_with_ip"] == 0:
        row["no_cfg_ip"] = 1
    tos = [t for t in rt.findall(".//textobject") if (t.get("type") or "").lower() == "text"]
    ip_card_cnt = 0
    any_canvas_ip = False
    tpls = {(n.get("template") or "").lower() for n in nodes}
    for to in tos:
        tname = (to.get("name") or "").strip()
        _, html = decode_data(to.findtext("data"))
        txt = strip_tags(html)
        if "&lt;" in txt or "&gt;" in txt:
            row["dbl_esc_arrows"] += 1
        if IP4_RE.search(txt):
            any_canvas_ip = True
        if tname.lower() == "card_addressing_summary" or "addressing summary" in txt.lower():
            row["has_summary_card"] = 1
        if tname.lower().startswith("ip_"):
            ip_card_cnt += 1
            if GEN_NODE_RE.search(txt):
                row["gen_node_cards"] += 1
            if "Host: R7-SAT" in txt:
                row["host_r7sat_cards"] += 1
        if GEN_LINK_RE.search(txt):
            row["gen_link_cards"] += 1
        if ("vios" in tpls or "viosl2" in tpls) and NXOS_IF_RE.search(txt):
            row["if_mismatches"] += 1
    if nodes and ip_card_cnt == 0:
        row["zero_ip_cards"] = 1
    if nodes and not any_canvas_ip:
        row["no_canvas_ip"] = 1
    if row["no_canvas_ip"]:
        row["status"] = "ZERO_CANVAS_IP"
    elif row["cfg_conflicts"]:
        row["status"] = "CFG_CONFLICT_REVIEW"
    elif row["no_cfg_ip"]:
        row["status"] = "NO_CFG_IP"
    elif row["gen_node_cards"] or row["gen_link_cards"] or row["dbl_esc_arrows"] or row["host_r7sat_cards"] or row["dup_cfg_removed"] or row["if_mismatches"]:
        row["status"] = "NEEDS_ENRICH"
    return row


PHASE4_BASENAMES = {
    "Lab_037_Webhook_Receiver_and_Config_Validation.unl",
    "Lab-1 Configuring Trunks.unl",
    "Lab-2 Configuring EtherChannels.unl",
    "Lab-3 An STP Walk Through.unl",
    "RS-MOCK-LAB.unl",
}


def _build_generic_card_html(tid, tname, top, left, z_idx, title, subtitle, lines, accent="#38bdf8"):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    sub_html = ""
    if subtitle:
        sub_html = (
            f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; '
            f'margin:0 0 2px 0; line-height:1.2; white-space:nowrap;">{html_mod.escape(subtitle, quote=False)}</div>'
        )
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
        f'<div style="background-color:#182232; border:1px solid {accent}; border-radius:8px; '
        f'padding:6px 10px; box-shadow:0 4px 6px -1px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; '
        f'margin:0 0 2px 0; line-height:1.25; white-space:nowrap;">{html_mod.escape(title, quote=False)}</div>'
        f'{sub_html}{body}</div></div>'
    )
    viols = xml_hygiene_violations(out)
    if viols:
        raise ValueError(f"Phase 4 card hygiene fail ({tname}): {viols}")
    ET.fromstring(f"<data>{out}</data>")
    return out


def _build_table_card_html(tid, tname, top, left, z_idx, title, headers, rows, accent="#38bdf8", subtitle=""):
    esc_id = html_mod.escape(str(tid), quote=True)
    esc_name = html_mod.escape(str(tname), quote=True)
    hdr_cells = "".join(
        f'<th style="text-align:left; padding:2px 8px; color:#94a3b8; border-bottom:1px solid #334155;">'
        f'{html_mod.escape(h, quote=False)}</th>'
        for h in headers
    )
    row_html = []
    for r in rows:
        cells = []
        for idx, val in enumerate(r):
            color = "#38bdf8" if idx == 0 else ("#cbd5e1" if idx == 1 else "#94a3b8")
            weight = "font-weight:700;" if idx == 0 else ""
            cells.append(
                f'<td style="padding:2px 8px; color:{color}; {weight} border-bottom:1px solid #1e293b;">'
                f'{html_mod.escape(str(val), quote=False)}</td>'
            )
        row_html.append("<tr>" + "".join(cells) + "</tr>")
    sub_html = (
        f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; margin:0 0 4px 0;">'
        f'{html_mod.escape(subtitle, quote=False)}</div>'
        if subtitle
        else ""
    )
    out = (
        f'<div id="customText{esc_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{esc_id}" name="{esc_name}" '
        f'style="position:absolute; display:inline-block; top:{int(round(top))}px; left:{int(round(left))}px; '
        f'cursor:move; z-index:{int(z_idx)};">'
        f'<div style="background-color:rgba(15, 23, 42, 0.95); border:1px solid {accent}; border-radius:8px; '
        f'padding:8px 12px; box-shadow:0 4px 12px rgba(0, 0, 0, 0.55); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; '
        f'letter-spacing:1px; margin:0 0 3px 0;">{html_mod.escape(title, quote=False)}</div>'
        f'{sub_html}'
        f'<table style="border-collapse:collapse; font-family:{MONO_FONT}; font-size:9px; white-space:nowrap;">'
        f'<tr>{hdr_cells}</tr>{"".join(row_html)}</table></div></div>'
    )
    viols = xml_hygiene_violations(out)
    if viols:
        raise ValueError(f"Phase 4 table card hygiene fail ({tname}): {viols}")
    ET.fromstring(f"<data>{out}</data>")
    return out


def _group_parallel_links(rt):
    """Return {(n1_name, n2_name): [(if1, if2, net_id), ...]} ordered by canonical node names."""
    net_eps = defaultdict(list)
    for nd in rt.findall(".//node"):
        nm = (nd.get("name") or nd.get("id") or "").strip()
        for ie in nd.findall("interface"):
            nid = (ie.get("network_id") or "").strip()
            if nid:
                net_eps[nid].append((nm, short_if(ie.get("name") or "")))
    pairs = defaultdict(list)
    for nid, eps in net_eps.items():
        if len(eps) != 2:
            continue
        (a, ia), (b, ib) = sorted(eps, key=lambda x: x[0])
        pairs[(a, b)].append((ia, ib, nid))
    for k in pairs:
        pairs[k].sort()
    return pairs


def _compress_if_list(if_names):
    """Compact ['e4/0', 'e4/1'] -> 'e4/0-1', keep mixed names readable."""
    if not if_names:
        return "-"
    by_slot = defaultdict(list)
    other = []
    for nm in sorted(set(if_names)):
        m = re.match(r"^([a-zA-Z]+)(\d+)/(\d+)$", nm)
        if m:
            by_slot[(m.group(1), int(m.group(2)))].append(int(m.group(3)))
        else:
            other.append(nm)
    parts = []
    for (pfx, slot), ports in sorted(by_slot.items()):
        ports = sorted(set(ports))
        ranges = []
        s = e = ports[0]
        for p in ports[1:]:
            if p == e + 1:
                e = p
            else:
                ranges.append(f"{s}-{e}" if s != e else f"{s}")
                s = e = p
        ranges.append(f"{s}-{e}" if s != e else f"{s}")
        parts.append(f"{pfx}{slot}/{','.join(ranges)}")
    parts.extend(other)
    return ", ".join(parts)


def apply_phase4_zero_ip(unl_path):
    """Phase 4 enricher for the 5 zero-canvas-IP lab types (writes `<Name> - Redesigned.unl`)."""
    base_dir = os.path.dirname(os.path.abspath(unl_path))
    fn = os.path.basename(unl_path)
    stem = os.path.splitext(fn)[0]
    if stem.lower().endswith("- redesigned"):
        raise ValueError(f"Refusing to re-redesign: {unl_path}")
    out_path = os.path.join(base_dir, f"{stem} - Redesigned.unl")

    tree = ET.parse(unl_path)
    rt = tree.getroot()
    rt.set("id", str(uuid.uuid4()))
    rt.set("name", f"{stem} - Redesigned")

    nodes = rt.findall(".//node")
    nodes_by_id = {str(n.get("id") or ""): n for n in nodes}
    node_xy = {
        (n.get("name") or "").strip(): (int(round(float(n.get("left") or 0))), int(round(float(n.get("top") or 0))))
        for n in nodes
    }
    objs = rt.find("objects")
    if objs is None:
        objs = ET.SubElement(rt, "objects")
    tos_el = objs.find("textobjects")
    if tos_el is None:
        tos_el = ET.SubElement(objs, "textobjects")

    # Deduplicate <configs> cleanly across entire <lab> (fixes broken Lab_037 cloud-init dup!)
    chosen_cfgs, dup_removed, _ = deduplicate_configs(rt, nodes_by_id)
    _remove_all_configs(rt)
    if chosen_cfgs:
        cfgs_el = ET.SubElement(objs, "configs")
        for nid in sorted(chosen_cfgs.keys(), key=lambda x: int(x) if x.isdigit() else 9999):
            b64 = encode_data(chosen_cfgs[nid], "b64")
            ce = ET.SubElement(cfgs_el, "config")
            ce.set("id", nid)
            ce.text = b64
            if nid in nodes_by_id:
                nodes_by_id[nid].set("config_data", b64)
                nodes_by_id[nid].set("config", "1")

    # Sanitize existing textobjects & find max ID / bounds
    max_to_id = 0
    existing_by_name = {}
    for to in list(tos_el.findall("textobject")):
        tid_s = str(to.get("id") or "")
        if tid_s.isdigit():
            max_to_id = max(max_to_id, int(tid_s))
        tname = (to.get("name") or "").strip()
        if tname:
            existing_by_name[tname.lower()] = to
        if (to.get("type") or "").lower() != "text":
            continue
        de = to.find("data")
        if de is None:
            continue
        enc_kind, html_s = decode_data(de.text)
        cleaned = sanitize_legacy_textobject_html(html_s)
        if cleaned != html_s:
            de.text = encode_data(cleaned, enc_kind)

    def _add_to(tname, html_s):
        nonlocal max_to_id
        max_to_id += 1
        te = ET.SubElement(tos_el, "textobject")
        te.set("id", str(max_to_id))
        te.set("name", tname)
        te.set("type", "text")
        ET.SubElement(te, "data").text = encode_data(html_s.replace('data-path="__ID__"', f'data-path="{max_to_id}"').replace('id="customText__ID__"', f'id="customText{max_to_id}"'), "raw")
        return max_to_id

    def _set_to(tname, html_builder):
        nonlocal max_to_id
        ex = existing_by_name.get(tname.lower())
        if ex is not None:
            tid_s = str(ex.get("id"))
            de = ex.find("data")
            if de is None:
                de = ET.SubElement(ex, "data")
            de.text = encode_data(html_builder(tid_s), "raw")
            return tid_s
        max_to_id += 1
        tid_s = str(max_to_id)
        te = ET.SubElement(tos_el, "textobject")
        te.set("id", tid_s)
        te.set("name", tname)
        te.set("type", "text")
        ET.SubElement(te, "data").text = encode_data(html_builder(tid_s), "raw")
        return tid_s

    cards_written = 0
    if fn == "Lab_037_Webhook_Receiver_and_Config_Validation.unl":
        nx, ny = node_xy.get("DEVBOX", (1022, 300))
        lines = [
            "Mode: Isolated standalone (0 NICs)",
            "Listen: 127.0.0.1:8080 (loopback)",
            "GET /health -> 200 {\"status\":\"ok\"}",
            "POST /events -> Bearer LAB_WEBHOOK_SECRET",
            "Targets: R1, R2 | Gi0/0, Gi0/1, Lo0",
            "App: /opt/cml-webhook/receiver.py",
            "Test: /opt/cml-webhook/probe.py",
        ]
        _set_to(
            "ip_DEVBOX",
            lambda tid: _build_generic_card_html(
                tid, "ip_DEVBOX", ny - 18, nx + 82, 1004,
                "DEVBOX", "Linux Alpine | Webhook Intent Validator", lines, accent="#38bdf8",
            ),
        )
        cards_written = 1

    elif fn == "Lab-1 Configuring Trunks.unl":
        # Exact workbook data from 1. Lab-1 Configuring Trunks.pptx (pure L2 switching lab)
        pairs = _group_parallel_links(rt)
        card_pos = {
            "SW1": (node_xy["SW1"][0] + 78, node_xy["SW1"][1] - 12),
            "SW2": (node_xy["SW2"][0] - 245, node_xy["SW2"][1] - 12),
            "SW3": (node_xy["SW3"][0] + 78, node_xy["SW3"][1] - 12),
            "SW4": (node_xy["SW4"][0] - 245, node_xy["SW4"][1] - 12),
            "SW5": (node_xy["SW5"][0] + 78, node_xy["SW5"][1] - 12),
            "SW6": (node_xy["SW6"][0] + 78, node_xy["SW6"][1] - 12),
        }
        roles = {
            "SW1": ("Core / Top Switch", ["e3/0-1 -> SW2 | e3/2-3 -> SW3"]),
            "SW2": ("VLAN Seed (VTP)", ["VLANs: 2-10, 100-400, 230-450", "e4/0-1 -> SW3 | e5/0-1 -> SW4 | e6/0-1 -> SW5"]),
            "SW3": ("Dist / Trunk Switch", ["e4/0-1 -> SW2 | e5/0-1 -> SW5 | e6/0-1 -> SW4"]),
            "SW4": ("Access / Dist Switch", ["e4/0-1 -> SW5 | e5/0-1 -> SW2 | e6/0-1 -> SW3"]),
            "SW5": ("Access / Dist Switch", ["e4/0-1 -> SW4 | e5/0-1 -> SW3 | e6/0-1 -> SW2"]),
            "SW6": ("Core / Bottom Switch", ["e3/0-1 -> SW4 | e3/2-3 -> SW5"]),
        }
        for nm, (role, extra) in roles.items():
            cx, cy = card_pos[nm]
            lines = ["Pure L2 IOL | Mgmt SVI: none", "Task 1: VTP mode transparent"] + extra
            _set_to(
                f"ip_{nm}",
                lambda tid, nm=nm, cx=cx, cy=cy, role=role, lines=lines: _build_generic_card_html(
                    tid, f"ip_{nm}", cy, cx, 1004, nm, role, lines, accent="#38bdf8",
                ),
            )
            cards_written += 1
        sum_rows = [
            ["SW2 e4/1 <-> SW3 e4/1", "dot1q trunk", "Allow: 230, +100 (e4/0: none)"],
            ["SW3 e5/0 <-> SW5 e5/0", "Dynamic active", "Allow: 350, +200"],
            ["SW3 e5/1 <-> SW5 e5/1", "Trunk/desirable->auto", "Prune: 2, 4-10"],
            ["SW4 e4/0 <-> SW5 e4/0", "DTP negotiate", "Allow: 450, +300"],
            ["SW4 e4/1 <-> SW5 e4/1", "Desirable <-> auto", "All except 450"],
            ["SW2 e5/0-1 <-> SW4 e5/0-1", "Permanent trunk", "e5/0: 240 | e5/1: except 240"],
            ["SW2 e6/0 <-> SW5 e6/0", "Permanent trunk", "Allow: 250, +400 (e6/1: none)"],
            ["SW3 e6/0-1 <-> SW4 e6/0-1", "DTP / nonegotiate", "Override -> Allow: All"],
        ]
        _set_to(
            "card_addressing_summary",
            lambda tid: _build_table_card_html(
                tid, "card_addressing_summary", 865, 560, 1002,
                "ADDRESSING & TRUNK POLICY SUMMARY",
                ["Link Pair", "Mode / DTP Policy", "VLAN Policy (Workbook)"],
                sum_rows,
                subtitle="Pure L2 IOL lab (0 IPv4 assigned) | Start configs kept clean for practice | 20 links total",
            ),
        )
        cards_written += 1

    elif fn == "Lab-2 Configuring EtherChannels.unl":
        # Exact workbook data from Lab-2 Configuring EtherChannels.pptx (includes real L3 34.1.1.0/24!)
        card_pos = {
            "SW2": (node_xy["SW2"][0] - 255, node_xy["SW2"][1] - 14),
            "SW3": (node_xy["SW3"][0] + 78, node_xy["SW3"][1] - 14),
            "SW4": (node_xy["SW4"][0] - 255, node_xy["SW4"][1] - 14),
            "SW5": (node_xy["SW5"][0] + 78, node_xy["SW5"][1] - 14),
        }
        node_specs = {
            "SW2": ("L2 Switch | LB: dst-mac", ["Pure L2 IOL | VLAN: TST", "e4/0-1 -> SW3: LACP (passive)", "e5/0-1 -> SW4: Static (mode on)", "e6/0-1 -> SW5: Trunk / spare"]),
            "SW3": ("L2/L3 Switch | Po L3 Endpoint", ["Po L3 (e6/0-1): 34.1.1.3/24", "e4/0-1 -> SW2: LACP (active)", "e5/0-1 -> SW5: Trunk | VLAN: TST", "No LACP/PAgP on L3 bundle"]),
            "SW4": ("L2/L3 Switch | Po L3 Endpoint", ["Po L3 (e6/0-1): 34.1.1.4/24", "e5/0-1 -> SW2: Static (mode on)", "e4/0-1 -> SW5: Trunk | VLAN: TST", "No LACP/PAgP on L3 bundle"]),
            "SW5": ("L2 Switch | Local VLAN TST", ["Pure L2 IOL | Mgmt SVI: none", "e5/0-1 -> SW3 | e4/0-1 -> SW4", "e6/0-1 -> SW2", "Shutdown unused ports (Task 1)"]),
        }
        for nm, (role, lines) in node_specs.items():
            cx, cy = card_pos[nm]
            _set_to(
                f"ip_{nm}",
                lambda tid, nm=nm, cx=cx, cy=cy, role=role, lines=lines: _build_generic_card_html(
                    tid, f"ip_{nm}", cy, cx, 1004, nm, role, lines, accent="#38bdf8",
                ),
            )
            cards_written += 1
        # Key EtherChannel midpoint badges
        badges = [
            ("badge_ec_23", "SW2", "SW3", "e4/0-1 <-> e4/0-1", "LACP Trunk (SW2 passive)", 0, -24),
            ("badge_ec_24", "SW2", "SW4", "e5/0-1 <-> e5/0-1", "Static mode on (L2 Trunk)", -20, 0),
            ("badge_ec_34", "SW3", "SW4", "e6/0-1 <-> e6/0-1", "L3 Po: 34.1.1.0/24 (.3 <-> .4)", 0, 0),
        ]
        for bname, a, b, ep, det, ox, oy in badges:
            ax, ay = node_xy[a]
            bx, by = node_xy[b]
            mx, my = (ax + bx) // 2 - 58 + ox, (ay + by) // 2 - 14 + oy
            _set_to(
                bname,
                lambda tid, bname=bname, my=my, mx=mx, ep=ep, det=det: build_link_badge_html(
                    tid, bname, my, mx, 1005, ep.split(" <-> ")[0], ep.split(" <-> ")[1], det,
                ),
            )
            cards_written += 1
        sum_rows = [
            ["SW2", "L2 / LACP Passive", "e4/0-1 -> SW3 | e5/0-1 -> SW4", "VLAN TST | lb dst-mac"],
            ["SW3", "L3 Po Endpoint", "e6/0-1 -> SW4 (static)", "34.1.1.3/24"],
            ["SW4", "L3 Po Endpoint", "e6/0-1 -> SW3 (static)", "34.1.1.4/24"],
            ["SW5", "L2 Switch", "e4/0-1 -> SW4 | e5/0-1 -> SW3", "VLAN TST | no IP"],
        ]
        _set_to(
            "card_addressing_summary",
            lambda tid: _build_table_card_html(
                tid, "card_addressing_summary", 650, 625, 1002,
                "ADDRESSING & ETHERCHANNEL SUMMARY",
                ["Node", "Role / Protocol", "Key Bundles", "IP / Notes"],
                sum_rows,
                subtitle="Workbook L3 bundle 34.1.1.0/24 (SW3 .3 <-> SW4 .4) | Start configs kept clean for practice",
            ),
        )
        cards_written += 1

    elif fn == "Lab-3 An STP Walk Through.unl":
        # Exact workbook data from Lab-3 An STP Walk Through.pptx (pure L2 PVST+/802.1D/MST lab)
        sw_pos = {
            "SW-1": (node_xy["SW-1"][0] - 255, node_xy["SW-1"][1] - 12),
            "SW-2": (node_xy["SW-2"][0] - 255, node_xy["SW-2"][1] - 12),
            "SW-3": (node_xy["SW-3"][0] + 78, node_xy["SW-3"][1] - 12),
            "SW-4": (node_xy["SW-4"][0] + 78, node_xy["SW-4"][1] - 12),
            "SW-5": (node_xy["SW-5"][0] - 255, node_xy["SW-5"][1] - 12),
            "SW-6": (node_xy["SW-6"][0] + 78, node_xy["SW-6"][1] - 12),
        }
        sw_specs = {
            "SW-1": ("MST Reg 123 | Root Bridge", ["Global Root | IST I1, I4 Root", "I1:V10-19 I2:V20-29 I3:V30-39 I4:V40-49", "Active: e2/1-2 (pure L2, no IP)"]),
            "SW-2": ("MST Reg 123 | IST Root I2", ["Rev 1 | VLANs: 10,20,30,40", "IST Root for Instance 2 (V20-29)", "Pure L2 IOL | Mgmt SVI: none"]),
            "SW-3": ("MST Reg 123 | IST Root I3", ["Rev 1 | VLANs: 10,20,30,40", "IST Root for Instance 3 (V30-39)", "Pure L2 IOL | Mgmt SVI: none"]),
            "SW-4": ("MST Reg 456 | Boundary SW", ["Rev 1 | I1:V10 I2:V20 I3:V30 I4:V40", "V20,40 RP: e3/1 (Task 7)", "Pure L2 IOL | Mgmt SVI: none"]),
            "SW-5": ("MST Reg 456 | Regional Root", ["Rev 1 | I1:V10 I2:V20 I3:V30 I4:V40", "Active: e2/1-2, e3/1-2, e6/1-2", "Pure L2 IOL | Mgmt SVI: none"]),
            "SW-6": ("MST Reg 456 | IST I1-I4 Root", ["Rev 1 | Root all except IST0", "Active: e4/1-2, e5/1-2", "Pure L2 IOL | Mgmt SVI: none"]),
        }
        for nm, (role, lines) in sw_specs.items():
            if nm not in node_xy:
                continue
            cx, cy = sw_pos.get(nm, (node_xy[nm][0] + 78, node_xy[nm][1] - 12))
            _set_to(
                f"ip_{nm}",
                lambda tid, nm=nm, cx=cx, cy=cy, role=role, lines=lines: _build_generic_card_html(
                    tid, f"ip_{nm}", cy, cx, 1004, nm, role, lines, accent="#38bdf8",
                ),
            )
            cards_written += 1
        max_ny = max(y for _, y in node_xy.values())
        min_nx = min(x for x, _ in node_xy.values())
        sum_rows = [
            ["SW-1, SW-2, SW-3", "MST Region 123 (Rev 1)", "I1:10-19 I2:20-29 I3:30-39 I4:40-49", "SW-1: Global + I1,I4 | SW-2: I2 | SW-3: I3"],
            ["SW-4, SW-5, SW-6", "MST Region 456 (Rev 1)", "I1:10 I2:20 I3:30 I4:40", "SW-5: Reg Root | SW-6: I1-I4 | SW-4: RP e3/1"],
        ]
        _set_to(
            "card_addressing_summary",
            lambda tid: _build_table_card_html(
                tid, "card_addressing_summary", max_ny + 115, max(80, min_nx - 80), 1002,
                "ADDRESSING & STP/MST REGION SUMMARY",
                ["Switches", "STP / MST Region", "Instance Mapping", "Root Bridge Roles"],
                sum_rows,
                subtitle="Pure L2 IOL lab (0 IPv4 assigned, 30 links) | VLANs 10, 20, 30, 40 | Start configs kept clean",
            ),
        )
        cards_written += 1

    elif fn == "RS-MOCK-LAB.unl":
        # 36-node blank CCIE mock pod: keep packed ring 100% uncluttered, place dual 18-row summary tables on right margin!
        peer_ports = defaultdict(list)
        for nd in nodes:
            nm = (nd.get("name") or "").strip()
            for ie in nd.findall("interface"):
                nid_net = (ie.get("network_id") or "").strip()
                if nid_net:
                    peer_ports[nm].append(short_if(ie.get("name") or ""))
        rows_all = []
        for nd in sorted(nodes, key=lambda x: (0 if (x.get("name") or "").startswith("R") else 1, int(re.findall(r"\d+", x.get("name") or "0")[0]) if re.findall(r"\d+", x.get("name") or "") else 999)):
            nm = (nd.get("name") or "").strip()
            num = re.findall(r"\d+", nm)
            idx = int(num[0]) if num else 0
            if nm.startswith("SW-"):
                role = "L2/L3 Core Switch"
                conv = f"SVI/VLAN per scenario ({len(peer_ports[nm])} links)"
            elif idx <= 6:
                role = "Core Router"
                conv = f"Lo0: {idx}.{idx}.{idx}.{idx}/32"
            else:
                role = "Edge / Branch Router"
                conv = f"Lo0: {idx}.{idx}.{idx}.{idx}/32"
            rows_all.append([nm, role, _compress_if_list(peer_ports[nm])[:28], conv])
        _set_to(
            "card_addressing_summary",
            lambda tid: _build_table_card_html(
                tid, "card_addressing_summary", 210, 1650, 1002,
                "ADDRESSING SUMMARY (ROUTERS R1-R18)",
                ["Node", "Tier / Role", "Wired Ports", "Scenario Convention"],
                rows_all[:18],
                subtitle="Blank CCIE Mock Pod (36 IOL, 78 links) — assign IPs per workbook",
            ),
        )
        _set_to(
            "card_addressing_summary_2",
            lambda tid: _build_table_card_html(
                tid, "card_addressing_summary_2", 210, 2240, 1002,
                "ADDRESSING SUMMARY (R19-R30 & SW1-SW6)",
                ["Node", "Tier / Role", "Wired Ports", "Scenario Convention"],
                rows_all[18:],
                subtitle="Pure L2/L3 core switches SW-1..SW-6 | Start configs kept blank",
            ),
        )
        cards_written = 2
    else:
        raise ValueError(f"Unsupported Phase 4 lab: {fn}")

    xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(rt, encoding="unicode") + "\n"
    ET.fromstring(xml_out)
    tmp_path = out_path + f".tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(xml_out)
    try:
        st = os.stat(unl_path)
        os.chmod(tmp_path, st.st_mode & 0o777)
        if hasattr(os, "chown"):
            os.chown(tmp_path, st.st_uid, st.st_gid)
    except OSError:
        pass
    os.replace(tmp_path, out_path)
    return {"out_path": out_path, "dup_removed": dup_removed, "cards_written": cards_written}


def run_self_test():
    ios_cfg = "hostname R1\ninterface Loopback0\n ip address 10.255.0.1 255.255.255.255\ninterface GigabitEthernet0/0\n ip vrf forwarding PROD\n ip address 10.1.12.1 255.255.255.252\n standby 1 ip 10.1.12.254\nrouter ospf 1\n network 10.0.0.0 0.255.255.255 area 0\nrouter bgp 65001\n neighbor 10.255.0.2 route-reflector-client\n"
    r1 = parse_node_config("1", "R1", "vios", "vios-15.9.3-M12", ios_cfg)
    assert r1["hostname"] == "R1" and r1["loopbacks"] == [("Lo0", "10.255.0.1/32")]
    assert r1["interfaces"]["Gi0/0"]["vrf"] == "PROD" and r1["bgp_rr"]
    nx = build_lab006_nxos_configs()
    lf = parse_node_config("3", "Leaf-1", "nxosv9k", "nxosv9k-10.6.2.F", nx["3"])
    assert lf["hostname"] == "Leaf-1" and lf["bgp_evpn"] and lf["vtep"] == "10.255.1.11/32" and "10010" in lf["vnis"]
    # Tightened dedup: different static routes/wildcards with SAME interface IP -> 0 conflict!
    xml_s = (
        '<lab><topology><nodes><node id="1" name="R1" template="vios"/></nodes></topology>'
        '<objects><configs>'
        '<config id="1">!\nhostname R1\nno enable secret\ninterface Loopback0\n ip address 1.1.1.1 255.255.255.255\ninterface GigabitEthernet0/0\n ip address 10.1.1.1 255.255.255.252\nip route 192.0.2.0 255.255.255.0 10.1.1.2\n</config>'
        '<config id="1">hostname R1\ninterface Ethernet0/0\n ip address 10.1.1.1 255.255.255.252\n</config>'
        '</configs></objects></lab>'
    )
    rt = ET.fromstring(xml_s)
    chosen, dup_c, confs = deduplicate_configs(rt, {"1": rt.find(".//node")})
    assert dup_c == 1 and not confs and "no enable secret" in chosen["1"], f"Dedup failed: {confs}"
    # True interface IP conflict IS caught
    xml_c = (
        '<lab><topology><nodes><node id="1" name="R1" template="vios"/></nodes></topology>'
        '<objects><configs>'
        '<config id="1">!\nhostname R1\ninterface GigabitEthernet0/0\n ip address 10.1.1.1 255.255.255.252\n</config>'
        '<config id="1">hostname R1\ninterface GigabitEthernet0/0\n ip address 10.9.9.9 255.255.255.252\n</config>'
        '</configs></objects></lab>'
    )
    rt_c = ET.fromstring(xml_c)
    _, _, confs_c = deduplicate_configs(rt_c, {"1": rt_c.find(".//node")})
    assert len(confs_c) == 1, "True interface IP conflict must be flagged"
    card = build_node_card_html("4", "ip_R1", 100, 200, 1002, r1)
    lcard = build_link_badge_html("8", "badge_transit_1", 150, 250, 1002, "Gi0/0", "Gi0/0", "10.1.12.0/30 (.1 <-> .2)")
    scard = build_summary_card_html("99", 500, 100, 1002, [r1, lf])
    for lbl, h in (("node", card), ("link", lcard), ("summary", scard)):
        assert not xml_hygiene_violations(h), f"{lbl} hygiene fail"
        ET.fromstring(f"<data>{h}</data>")
    # Regression test: legacy <lab><configs> + <objects><configs> duplicate removal + entity/<br> sanitization
    import tempfile
    legacy_html = '<div>A&nbsp;&bull;&middot;&harr;B<br>C<br class="x">D<br />E</div>'
    clean_html = sanitize_legacy_textobject_html(legacy_html)
    assert not xml_hygiene_violations(clean_html), f"Legacy sanitize failed: {clean_html}"
    ET.fromstring(f"<data>{clean_html}</data>")
    with tempfile.TemporaryDirectory() as td:
        src_p = os.path.join(td, "DupTest.unl")
        src_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<lab id="11111111-1111-1111-1111-111111111111" name="DupTest">'
            '<topology><nodes><node id="1" name="R1" type="qemu" template="vios" image="vios-15.9.3-M10" left="100" top="100"/></nodes></topology>'
            '<configs><config id="1">' + encode_data("hostname R1\ninterface Gi0/0\n ip address 10.1.1.1 255.255.255.252\n", "b64") + '</config></configs>'
            '<objects>'
            '<configs><config id="1">' + encode_data("!\nhostname R1\nno enable secret\ninterface Gi0/0\n ip address 10.1.1.1 255.255.255.252\n", "b64") + '</config></configs>'
            '<textobjects><textobject id="5" name="note_legacy" type="text"><data>' + encode_data(legacy_html, "b64") + '</data></textobject></textobjects>'
            '</objects></lab>'
        )
        with open(src_p, "w", encoding="utf-8") as f:
            f.write(src_xml)
        res = apply_enrichment(src_p, normalize_m10=True)
        out_rt = ET.parse(res["out_path"]).getroot()
        cids = [c.get("id") for c in out_rt.findall(".//configs/config")]
        assert cids == ["1"] and len(out_rt.findall(".//configs")) == 1, f"Duplicate <configs> remained: {cids}"
        assert out_rt.find(".//node").get("image") == "vios-15.9.3-M12"
        _, out_h = decode_data(out_rt.findtext(".//textobject/data"))
        assert not xml_hygiene_violations(out_h), f"Output legacy textobject hygiene fail: {out_h}"
    # Regression test: #cloud-config line-1 wins over converter-corrupted "hostname X\n#cloud-config"
    xml_cc = (
        '<lab><topology><nodes><node id="1" name="DEVBOX" template="linux"/></nodes></topology>'
        '<objects><configs>'
        '<config id="1">' + encode_data("hostname DEVBOX\n#cloud-config\nhostname: DEVBOX\n", "b64") + '</config>'
        '<config id="1">' + encode_data("#cloud-config\nhostname: DEVBOX\n", "b64") + '</config>'
        '</configs></objects></lab>'
    )
    rt_cc = ET.fromstring(xml_cc)
    ch_cc, dup_cc, _ = deduplicate_configs(rt_cc, {"1": rt_cc.find(".//node")})
    assert dup_cc == 1 and ch_cc["1"].startswith("#cloud-config"), f"Cloud-config dedup picked broken header: {ch_cc['1'][:40]!r}"
    print("[PASS] enrich-lab-cards.py Phase 4 self-tests passed (IOS, NX-OS VXLAN, dedup, #cloud-config, entities/<br>, XML hygiene).")


def main():
    ap = argparse.ArgumentParser(description="Deterministic per-lab IP/hostname/protocol card enricher")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--root", default="/opt/unetlab/labs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply-file", default="", help="Create `<Name> - Redesigned.unl` alongside this single original .unl")
    ap.add_argument("--batch", action="store_true", help="Phase 3 batch: generate `<Name> - Redesigned.unl` for all config-backed in-scope labs (+ Lab_006 Option 2A)")
    ap.add_argument("--phase4", action="store_true", help="Phase 4: generate `<Name> - Redesigned.unl` for Lab-1/2/3, RS-MOCK-LAB, and Lab_037 x4")
    ap.add_argument("--normalize-m10-to-m12", action="store_true", help="Normalize vios-15.9.3-M10 -> vios-15.9.3-M12 inside generated Redesigned files")
    ap.add_argument("--upgrade-lab006-nxosv9k", action="store_true", help="Upgrade Lab_006 to nxosv9k-10.6.2.F VXLAN EVPN")
    ap.add_argument("--report-csv", default="")
    ap.add_argument("--conflicts-csv", default="")
    ap.add_argument("--exclude", action="append", default=[])
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return

    if args.apply_file:
        res = apply_enrichment(args.apply_file, upgrade_lab006=args.upgrade_lab006_nxosv9k, normalize_m10=args.normalize_m10_to_m12)
        print("APPLIED_REDESIGNED:", res)
        return

    if args.phase4:
        p4_results = []
        p4_errors = []
        for dp, dns, fns in os.walk(args.root):
            dns[:] = sorted(d for d in dns if d.lower() not in (set(DEFAULT_EXCLUDES) | {e.lower() for e in args.exclude}))
            for fn in sorted(fns):
                if fn not in PHASE4_BASENAMES:
                    continue
                fp = os.path.join(dp, fn)
                if should_exclude(fp, args.root, args.exclude):
                    continue
                try:
                    res = apply_phase4_zero_ip(fp)
                    p4_results.append((os.path.relpath(res["out_path"], args.root).replace("\\", "/"), res["dup_removed"], res["cards_written"]))
                except Exception as e:
                    p4_errors.append((os.path.relpath(fp, args.root).replace("\\", "/"), str(e)))
        print(f"PHASE4_ROOT={args.root} APPLIED={len(p4_results)} ERRORS={len(p4_errors)}")
        for row in p4_results:
            print("  PHASE4_OK:", row)
        for er in p4_errors:
            print("  PHASE4_ERR:", er)
        sys.exit(1 if p4_errors else 0)

    if args.batch:
        applied_rows = []
        conflict_rows = []
        skipped_zero_ip = []
        errors = []
        for dp, dns, fns in os.walk(args.root):
            dns[:] = sorted(d for d in dns if d.lower() not in (set(DEFAULT_EXCLUDES) | {e.lower() for e in args.exclude}))
            for fn in sorted(fns):
                if not fn.endswith(".unl"):
                    continue
                fp = os.path.join(dp, fn)
                if should_exclude(fp, args.root, args.exclude):
                    continue
                is_l6 = "Lab_006_Nexus_VXLAN_EVPN_Spine_Leaf_Fabric.unl" == fn
                aud = audit_single_lab(fp, args.root)
                if aud["status"] == "PARSE_ERROR":
                    errors.append((aud["rel_path"], aud["parse_error"]))
                    continue
                if aud["no_canvas_ip"] and not is_l6:
                    skipped_zero_ip.append(aud["rel_path"])
                    continue
                try:
                    res = apply_enrichment(fp, upgrade_lab006=is_l6, normalize_m10=args.normalize_m10_to_m12)
                    applied_rows.append({
                        "track": aud["track"],
                        "rel_path": aud["rel_path"],
                        "out_path": os.path.relpath(res["out_path"], args.root).replace("\\", "/"),
                        "nodes": aud["nodes"],
                        "dup_removed": res["dup_removed"],
                        "conflicts": res["conflicts"],
                        "updated_cards": res["updated_cards"],
                        "updated_links": res["updated_links"],
                        "fixed_arrows": res["fixed_arrows"],
                        "added_summary": int(res["added_summary"]),
                        "m10_upgraded": res["m10_upgraded"],
                        "lab006_nxosv9k": int(is_l6),
                    })
                    if res["conflicts"]:
                        conflict_rows.append({"track": aud["track"], "rel_path": aud["rel_path"], "conflicts": res["conflicts"], "detail": res["conflict_detail"]})
                except Exception as e:
                    errors.append((aud["rel_path"], str(e)))
        if args.report_csv:
            os.makedirs(os.path.dirname(os.path.abspath(args.report_csv)), exist_ok=True)
            with open(args.report_csv, "w", encoding="utf-8", newline="") as f:
                cols = list(applied_rows[0].keys()) if applied_rows else ["track", "rel_path"]
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(applied_rows)
        if args.conflicts_csv:
            os.makedirs(os.path.dirname(os.path.abspath(args.conflicts_csv)), exist_ok=True)
            with open(args.conflicts_csv, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["track", "rel_path", "conflicts", "detail"])
                w.writeheader()
                w.writerows(conflict_rows)
        print(f"BATCH_ROOT={args.root}")
        print(f"BATCH_APPLIED={len(applied_rows)} SKIPPED_ZERO_IP={len(skipped_zero_ip)} ERRORS={len(errors)}")
        print(f"BATCH_SUMS: dup_removed={sum(r['dup_removed'] for r in applied_rows)} cards={sum(r['updated_cards'] for r in applied_rows)} links={sum(r['updated_links'] for r in applied_rows)} arrows={sum(r['fixed_arrows'] for r in applied_rows)} summaries={sum(r['added_summary'] for r in applied_rows)} m10_to_m12={sum(r['m10_upgraded'] for r in applied_rows)} lab006_nxos={sum(r['lab006_nxosv9k'] for r in applied_rows)}")
        print(f"BATCH_CONFLICT_LABS={len(conflict_rows)}")
        if skipped_zero_ip:
            print("SKIPPED_ZERO_IP_LIST:", skipped_zero_ip)
        if errors:
            print("BATCH_ERRORS_SAMPLE:", errors[:10])
        sys.exit(1 if errors else 0)

    if not args.dry_run:
        print("Specify --self-test, --dry-run, or --apply-file.", file=sys.stderr)
        sys.exit(2)

    rows = []
    for dp, dns, fns in os.walk(args.root):
        dns[:] = sorted(d for d in dns if d.lower() not in (set(DEFAULT_EXCLUDES) | {e.lower() for e in args.exclude}))
        for fn in sorted(fns):
            if not fn.endswith(".unl"):
                continue
            fp = os.path.join(dp, fn)
            if should_exclude(fp, args.root, args.exclude):
                continue
            rows.append(audit_single_lab(fp, args.root))
    if args.report_csv:
        os.makedirs(os.path.dirname(os.path.abspath(args.report_csv)), exist_ok=True)
        with open(args.report_csv, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["track", "rel_path", "status"])
            w.writeheader()
            w.writerows(rows)
    st_cnt = Counter(r["status"] for r in rows)
    print(f"IN_SCOPE_LABS={len(rows)} STATUS={dict(st_cnt)} TRUE_CFG_CONFLICTS={sum(1 for r in rows if r['cfg_conflicts'])}")


if __name__ == "__main__":
    main()
