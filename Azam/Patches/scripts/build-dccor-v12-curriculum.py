#!/usr/bin/env python3
"""Deterministic builder for the complete 24-lab Cisco 350-601 DCCOR v1.2 curriculum.

Performs Phases 0-6 cleanly across R9-Master (/opt/unetlab/labs) and local D: drive:
  - Phase 0:
      * Fix Lab_007 missing image linux-ubuntu-22.04 -> linux-ubuntu-24.04-server (preserves visual layout).
      * Refresh Lab_006 & Lab_007 Tasks.docx, Task-01/02/03, Quiz.txt, Baseline_Overview (on D:).
      * Move Lab_001_Automation_Lab_v3 -> 9-Beyond_Official_Syllabus/ & fix 24 vios servers -> linux-alpine-base-3.23.3.
      * Fix 01_CML_Topology 3 vios server/GW nodes -> linux-alpine-base-3.23.3.
      * DELETE redundant Lab_002_NDFC_Pod_pod_num & Lab_003_Automation_Lab_Pod_pod_num outright (per user approval).
  - Phases 1-5:
      * Build all 20 blueprint-aligned new labs (<=24 GiB each, ACI 1.4.a-c & 5.1.b excluded for external ACI VM).
      * Strict AGENTS.md XML/HTML hygiene (zero <svg>, zero named entities, <br/>, ASCII b64, 1:1 data-path).
  - Phase 6:
      * Generate full companion folders on D: (1. Base-Config, 2. Tasks, Quiz.txt, Tasks.docx).
      * Regenerate Progress_Tracker.txt & DCCOR 350-601 v1.2 - Blueprint Master Lab Matrix.docx (24 labs).
"""

import argparse
import base64
import html as html_mod
import os
import re
import shutil
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dccor_curriculum_data import NEW_LABS

DCCOR_REL = os.path.join("2 - DC - Cert Tracks", "1 - 350-601-DCCOR-v1-2")
SOP_FONT = "'Segoe UI', Roboto, Arial, sans-serif"
MONO_FONT = "Consolas, monospace"

NODE_KINDS = {
    "nxos": {
        "template": "nxosv9k",
        "image": "nxosv9k-10.6.2.F",
        "cpu": "2",
        "ram": "6144",
        "cpulimit": "0",
        "ethernet": "8",
        "console": "telnet",
        "icon": "Switch-2D-DC-NX-Blue-S.svg",
        "qemu_options": "-machine type=pc,accel=kvm -serial mon:stdio -nographic -enable-kvm -vga none -cpu host,+invtsc,migratable=no",
    },
    "ubuntu_srv": {
        "template": "linux",
        "image": "linux-ubuntu-24.04-server",
        "cpu": "2",
        "ram": "2048",
        "cpulimit": "1",
        "ethernet": "2",
        "console": "telnet",
        "icon": "c_server_blue.svg",
        "qemu_nic": "virtio-net-pci",
        "qemu_options": "-machine type=pc,accel=kvm -serial mon:stdio -nographic -vga none -cpu host,+invtsc,migratable=no -device virtio-balloon-pci",
    },
    "ubuntu_netops": {
        "template": "linux",
        "image": "linux-ubuntu-24.04-netops",
        "cpu": "2",
        "ram": "2048",
        "cpulimit": "1",
        "ethernet": "2",
        "console": "telnet",
        "icon": "c_server-cluster.svg",
        "qemu_nic": "virtio-net-pci",
        "qemu_options": "-machine type=pc,accel=kvm -serial mon:stdio -nographic -vga none -cpu host,+invtsc,migratable=no -device virtio-balloon-pci",
    },
    "alpine": {
        "template": "linux",
        "image": "linux-alpine-base-3.23.3",
        "cpu": "1",
        "ram": "512",
        "cpulimit": "1",
        "ethernet": "2",
        "console": "telnet",
        "icon": "c_client.svg",
        "qemu_nic": "virtio-net-pci",
        "qemu_options": "-machine type=pc,accel=kvm -serial mon:stdio -nographic -vga none -cpu host,+invtsc,migratable=no -device virtio-balloon-pci",
    },
    "rxe": {
        "template": "linux",
        "image": "linux-rxe-trixie-0.1.10",
        "cpu": "2",
        "ram": "1536",
        "cpulimit": "1",
        "ethernet": "2",
        "console": "telnet",
        "icon": "c_server_green.svg",
        "qemu_nic": "virtio-net-pci",
        "qemu_options": "-machine type=pc,accel=kvm -serial mon:stdio -nographic -vga none -cpu host,+invtsc,migratable=no -device virtio-balloon-pci",
    },
}

BAD_ENT_RE = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)[a-zA-Z][a-zA-Z0-9]+;")
UNCLOSED_BR_RE = re.compile(r"<br\b[^>]*?(?<!/)>", re.I)


def b64_ascii(text):
    ascii_t = "".join(ch if ord(ch) < 128 else f"&#{ord(ch)};" for ch in (text or ""))
    return base64.b64encode(ascii_t.encode("ascii")).decode("ascii")


def b64_cfg(text):
    return base64.b64encode((text or "").encode("utf-8")).decode("ascii")


def check_hygiene(h):
    assert "<svg" not in h.lower(), "SVG forbidden"
    assert not BAD_ENT_RE.search(h), f"Named entity found: {BAD_ENT_RE.findall(h)}"
    assert not UNCLOSED_BR_RE.search(h), "Unclosed <br> found"
    ET.fromstring(f"<data>{h}</data>")


def write_docx(out_path, title, paragraphs):
    """Create a valid minimal OOXML .docx using stdlib zipfile (opens in Word & LibreOffice)."""
    def _esc(s):
        return html_mod.escape(str(s or ""), quote=False)

    p_xml = []
    p_xml.append(
        f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="32"/><w:color w:val="0B3B66"/></w:rPr>'
        f'<w:t xml:space="preserve">{_esc(title)}</w:t></w:r></w:p>'
    )
    for kind, text in paragraphs:
        if kind == "h2":
            p_xml.append(
                f'<w:p><w:pPr><w:spacing w:before="180" w:after="60"/></w:pPr>'
                f'<w:r><w:rPr><w:b/><w:sz w:val="24"/><w:color w:val="1D4ED8"/></w:rPr>'
                f'<w:t xml:space="preserve">{_esc(text)}</w:t></w:r></w:p>'
            )
        else:
            p_xml.append(
                f'<w:p><w:r><w:rPr><w:sz w:val="20"/></w:rPr>'
                f'<w:t xml:space="preserve">{_esc(text)}</w:t></w:r></w:p>'
            )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>' + "".join(p_xml) + '<w:sectPr/></w:body></w:document>'
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct_xml)
        z.writestr("_rels/.rels", rels_xml)
        z.writestr("word/document.xml", doc_xml)


def _node_card_lines(n):
    kind = n["kind"]
    cfg = n["cfg"]
    if kind == "nxos":
        lines = []
        cur = None
        for ln in cfg.splitlines():
            if ln.strip() == "!":
                cur = None
                continue
            m = re.match(r"^\s*interface\s+(\S+)", ln, re.I)
            if m:
                cur = m.group(1).replace("Ethernet", "Eth").replace("loopback", "Lo").replace("port-channel", "Po")
                continue
            if cur:
                mi = re.match(r"^\s*ip(?:v6)?\s+address\s+(\S+)", ln, re.I)
                if mi:
                    lines.append(f"{cur}: {mi.group(1)}")
        role = "NX-OSv9k 10.6.2.F"
        for tok, lbl in (("vpc domain", "vPC"), ("feature ospf", "OSPF"), ("feature bgp", "BGP"), ("feature pim", "PIM"), ("feature nxapi", "NX-API"), ("feature tacacs+", "TACACS+")):
            if tok in cfg.lower() and lbl not in role:
                role += f" | {lbl}"
                if role.count("|") >= 2:
                    break
        return role, lines[:6] or ["L2 / Mgmt Ready"]
    if "dccor-sim" in cfg:
        m = re.search(r"127\.0\.0\.1:(\d+)", cfg)
        p = m.group(1) if m else "8080"
        m2 = re.search(r"/opt/dccor-sim/(\S+\.py)", cfg)
        sc = m2.group(1) if m2 else "sim.py"
        return "Ubuntu 24.04 NetOps (Mock Sim)", [f"REST: http://127.0.0.1:{p}/health", f"CLI: python3 /opt/dccor-sim/{sc}", "Mode: Standalone (0 NICs)"]
    lines = []
    for m in re.finditer(r"ip addr add (\S+) dev (\S+)", cfg):
        lines.append(f"{m.group(2)}: {m.group(1)}")
    mg = re.search(r"default via (\S+)", cfg)
    if mg:
        lines.append(f"GW: {mg.group(1)}")
    role_map = {"ubuntu_srv": "Ubuntu 24.04 Server", "ubuntu_netops": "Ubuntu 24.04 NetOps", "alpine": "Alpine Linux 3.23", "rxe": "Linux Soft-RoCE (RDMA)"}
    return role_map.get(kind, "Linux Host"), lines[:5] or ["Ready"]


def build_unl_xml(spec):
    lab_uuid = str(uuid.uuid4())
    rt = ET.Element("lab", {
        "name": spec["name"],
        "id": lab_uuid,
        "version": "1",
        "author": "Azam Basha",
        "countdown": "",
        "scripttimeout": "300",
        "lock": "0",
    })
    topo = ET.SubElement(rt, "topology")
    nodes_el = ET.SubElement(topo, "nodes")
    nets_el = ET.SubElement(topo, "networks")
    objs = ET.SubElement(rt, "objects")
    tos_el = ET.SubElement(objs, "textobjects")
    cfgs_el = ET.SubElement(objs, "configs")

    # Map links per node interface
    if_by_node = {n["id"]: [] for n in spec["nodes"]}
    for lk in spec["links"]:
        nid_a, idx_a, nm_a = lk["a"]
        nid_b, idx_b, nm_b = lk["b"]
        st = lk.get("style", "solid")
        if_by_node[nid_a].append((idx_a, nm_a, lk["id"], st))
        if_by_node[nid_b].append((idx_b, nm_b, lk["id"], st))
        ET.SubElement(nets_el, "network", {
            "id": lk["id"],
            "type": "bridge",
            "name": f"Net-{lk['id']}",
            "left": "600",
            "top": "250",
            "visibility": "0",
            "icon": "lan.png",
        })

    node_map = {n["id"]: n for n in spec["nodes"]}
    xs = [n["x"] for n in spec["nodes"]]
    ys = [n["y"] for n in spec["nodes"]]
    box_l = max(40, min(xs) - 290)
    box_r = max(xs) + 330
    box_t = max(130, min(ys) - 90)
    box_b = max(ys) + 150
    box_w = max(920, box_r - box_l)
    box_h = max(360, box_b - box_t)
    cx = box_l + box_w // 2

    for n in spec["nodes"]:
        k = NODE_KINDS[n["kind"]]
        b64 = b64_cfg(n["cfg"])
        attrs = {
            "id": n["id"],
            "name": n["name"],
            "type": "qemu",
            "template": k["template"],
            "image": k["image"],
            "cpu": k["cpu"],
            "ram": k["ram"],
            "nvram": "1024",
            "serial": "0",
            "ethernet": k["ethernet"],
            "delay": "0",
            "config": "1",
            "config_data": b64,
            "console": k["console"],
            "icon": k["icon"],
            "left": str(n["x"]),
            "top": str(n["y"]),
            "width": "",
            "size": "0",
            "mtu": "9000",
            "backspace": "127",
            "terminaltype": "linux",
            "lock": "0",
            "cluster_host": "0",
            "cpulimit": k["cpulimit"],
            "qemu_options": k["qemu_options"],
        }
        if "qemu_nic" in k:
            attrs["qemu_nic"] = k["qemu_nic"]
        ne = ET.SubElement(nodes_el, "node", attrs)
        for idx, inm, net_id, st in sorted(if_by_node[n["id"]], key=lambda x: int(x[0])):
            ET.SubElement(ne, "interface", {
                "id": idx,
                "name": inm,
                "type": "ethernet",
                "network_id": net_id,
                "style": st,
                "linkstyle": "Straight",
                "color": "",
                "curviness": "10",
                "round": "30",
            })
        ce = ET.SubElement(cfgs_el, "config", {"id": n["id"]})
        ce.text = b64

    to_id = 0

    def add_text(tname, html_s):
        nonlocal to_id
        to_id += 1
        check_hygiene(html_s)
        te = ET.SubElement(tos_el, "textobject", {"id": str(to_id), "name": tname, "type": "text"})
        ET.SubElement(te, "data").text = b64_ascii(html_s)

    # 1. Dashed domain container (square/textobject HTML)
    to_id += 1
    dc_html = (
        f'<div id="customShape{to_id}" class="customShape context-menu" data-path="{to_id}" '
        f'style="position:absolute; top:{box_t}px; left:{box_l}px; width:{box_w}px; height:{box_h}px; '
        f'border:2px dashed #38bdf8; border-radius:10px; background-color:rgba(15, 23, 42, 0.25); '
        f'z-index:990; box-sizing:border-box; pointer-events:auto;"></div>'
    )
    te_dc = ET.SubElement(tos_el, "textobject", {"id": str(to_id), "name": "domain_container", "type": "text"})
    ET.SubElement(te_dc, "data").text = b64_ascii(dc_html)

    # 2. SOP Lab_Header (Phase 2.1/2.3 allowlist compliant, zero SVG)
    hdr_l = max(80, cx - 360)
    hdr_id = to_id + 1
    hdr_html = (
        f'<div id="customText{hdr_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{hdr_id}" name="Lab_Header" data-pnq-sop-hdr="1" '
        f'style="position:absolute; display:inline-block; top:{max(20, box_t - 96)}px; left:{hdr_l}px; '
        f'cursor:move; z-index:1000; width:720px; padding:0; box-sizing:border-box;">'
        f'<div style="display:block; text-align:center; padding:8px 22px; border-radius:8px; '
        f'border:1px solid rgba(56, 189, 248, 0.48); border-top:3px solid #38bdf8; '
        f'background-color:rgba(15, 23, 42, 0.96); box-shadow:0 6px 18px -3px rgba(0, 0, 0, 0.75); box-sizing:border-box;">'
        f'<div style="margin:0 0 3px 0; text-align:center;">'
        f'<span style="display:inline-block; background-color:#38bdf8; color:#000000; '
        f'font-family:{SOP_FONT}; font-size:10px; font-weight:700; letter-spacing:1px; '
        f'padding:2px 8px; border-radius:4px;">{html_mod.escape(spec["badge"], quote=False)}</span></div>'
        f'<p style="color:#38bdf8; font-family:{SOP_FONT}; font-size:20px; font-weight:700; '
        f'letter-spacing:0.5px; margin:0; line-height:1.25;">{html_mod.escape(spec["title"], quote=False)}</p>'
        f'<p style="color:#94a3b8; font-family:{SOP_FONT}; font-size:11px; margin:3px 0 0 0; line-height:1.25;">'
        f'{html_mod.escape(spec["subtitle"], quote=False)}</p></div></div>'
    )
    add_text("Lab_Header", hdr_html)

    # 3. Domain Badge
    db_id = to_id + 1
    db_html = (
        f'<div id="customText{db_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{db_id}" name="domain_badge" '
        f'style="position:absolute; display:inline-block; top:{box_t - 12}px; left:{box_l + 18}px; '
        f'cursor:move; z-index:1001;">'
        f'<div style="background-color:#06b6d4; color:#000000; font-family:{SOP_FONT}; font-size:10px; '
        f'font-weight:700; letter-spacing:0.8px; padding:3px 10px; border-radius:4px;">'
        f'DCCOR 350-601 v1.2 | {html_mod.escape(spec["bp_refs"], quote=False)} | {spec["ram_gb"]} GiB RAM</div></div>'
    )
    add_text("domain_badge", db_html)

    # 4. Node IP/Role Cards
    mid_x = sum(xs) / len(xs)
    for n in spec["nodes"]:
        role, lines = _node_card_lines(n)
        nid_t = to_id + 1
        card_l = (n["x"] + 82) if (len(spec["nodes"]) == 1 or n["x"] >= mid_x) else max(box_l + 16, n["x"] - 250)
        card_t = n["y"] - 10
        body = "".join(
            f'<div style="color:#cbd5e1; font-family:{MONO_FONT}; font-size:10px; margin:1px 0; line-height:1.25; white-space:nowrap;">'
            f'{html_mod.escape(ln, quote=False)}</div>'
            for ln in lines
        )
        nh = (
            f'<div id="customText{nid_t}" class="customShape customText context-menu ck-content" '
            f'data-path="{nid_t}" name="ip_{html_mod.escape(n["name"], quote=True)}" '
            f'style="position:absolute; display:inline-block; top:{card_t}px; left:{card_l}px; cursor:move; z-index:1004;">'
            f'<div style="background-color:#182232; border:1px solid #38bdf8; border-radius:8px; '
            f'padding:6px 10px; box-shadow:0 4px 6px -1px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
            f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; margin:0 0 2px 0; white-space:nowrap;">'
            f'{html_mod.escape(n["name"], quote=False)}</div>'
            f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; margin:0 0 2px 0; white-space:nowrap;">'
            f'{html_mod.escape(role, quote=False)}</div>'
            f'{body}</div></div>'
        )
        add_text(f"ip_{n['name']}", nh)

    # 5. Link Transit Badges
    placed = []
    for lk in spec["links"]:
        na, nb = node_map[lk["a"][0]], node_map[lk["b"][0]]
        mx = (na["x"] + nb["x"]) // 2 - 70
        my = (na["y"] + nb["y"]) // 2 - 14
        for px, py in placed:
            if abs(px - mx) < 120 and abs(py - my) < 36:
                my += 42
        placed.append((mx, my))
        lid_t = to_id + 1
        lh = (
            f'<div id="customText{lid_t}" class="customShape customText context-menu ck-content" '
            f'data-path="{lid_t}" name="badge_transit_{lk["id"]}" '
            f'style="position:absolute; display:inline-block; top:{my}px; left:{mx}px; cursor:move; z-index:1005;">'
            f'<div style="background-color:rgba(15, 23, 42, 0.92); border:1px solid #334155; border-radius:6px; '
            f'padding:3px 7px; box-shadow:0 2px 6px rgba(0, 0, 0, 0.45); text-align:center; box-sizing:border-box;">'
            f'<div style="color:#38bdf8; font-family:{MONO_FONT}; font-size:9px; font-weight:700; white-space:nowrap;">'
            f'{html_mod.escape(lk["a"][2] + " <-> " + lk["b"][2], quote=False)}</div>'
            f'<div style="color:#94a3b8; font-family:{MONO_FONT}; font-size:9px; margin:1px 0 0 0; white-space:nowrap;">'
            f'{html_mod.escape(lk["detail"], quote=False)}</div></div></div>'
        )
        add_text(f"badge_transit_{lk['id']}", lh)

    # 6. Lab-specific Objectives Card
    obj_id = to_id + 1
    obj_lines = "".join(
        f'<div style="color:#cbd5e1; font-family:{SOP_FONT}; font-size:11px; margin:2px 0; line-height:1.35;">'
        f'{html_mod.escape(ol, quote=False)}</div>'
        for ol in spec["objectives"]
    )
    oh = (
        f'<div id="customText{obj_id}" class="customShape customText context-menu ck-content" '
        f'data-path="{obj_id}" name="card_objectives" '
        f'style="position:absolute; display:inline-block; top:{box_t + box_h + 24}px; left:{max(80, cx - 340)}px; '
        f'cursor:move; z-index:1002; width:680px;">'
        f'<div style="background-color:rgba(15, 23, 42, 0.95); border:1px solid #334155; border-left:3px solid #38bdf8; '
        f'border-radius:8px; padding:10px 14px; box-shadow:0 4px 12px rgba(0, 0, 0, 0.5); box-sizing:border-box;">'
        f'<div style="color:#38bdf8; font-family:{SOP_FONT}; font-size:11px; font-weight:700; letter-spacing:0.8px; margin:0 0 4px 0;">'
        f'LAB EXECUTION OBJECTIVES ({html_mod.escape(spec["bp_refs"], quote=False)}):</div>'
        f'{obj_lines}</div></div>'
    )
    add_text("card_objectives", oh)

    xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(rt, encoding="unicode") + "\n"
    ET.fromstring(xml_out)
    return xml_out


def write_lab_companion_docs(lab_dir, spec):
    """Create 1. Base-Config, 2. Tasks, Quiz.txt, and Tasks.docx inside lab_dir (D: drive)."""
    bc_dir = os.path.join(lab_dir, "1. Base-Config")
    tk_dir = os.path.join(lab_dir, "2. Tasks")
    sol_dir = os.path.join(tk_dir, "0. Full-Final-Solution")
    os.makedirs(bc_dir, exist_ok=True)
    os.makedirs(sol_dir, exist_ok=True)

    ov_lines = [
        "=" * 80,
        f"{spec['name']} - BASELINE OVERVIEW",
        f"Blueprint: 350-601 DCCOR v1.2 | Topics: {spec['bp_refs']} | OCG 2nd Ed: {spec['ocg_ref']}",
        f"PNetLab UI: https://192.168.1.23 | Estimated RAM: {spec['ram_gb']} GiB",
        "=" * 80,
        "",
    ]
    for n in spec["nodes"]:
        k = NODE_KINDS[n["kind"]]
        ov_lines.append(f"  {n['id']:>2}. {n['name']:<20} ({k['template']}/{k['image']}) -> {n['id']}. {n['name']}.txt")
        for out_d in (bc_dir, sol_dir):
            with open(os.path.join(out_d, f"{n['id']}. {n['name']}.txt"), "w", encoding="utf-8", newline="\n") as f:
                f.write(n["cfg"].rstrip() + "\n")
    with open(os.path.join(bc_dir, "0. Baseline_Overview.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(ov_lines) + "\n")

    t_labels = ["[Beginner]", "[Intermediate]", "[Advanced]"]
    for idx, (tk, desc) in enumerate(spec["tasks"]):
        lbl = t_labels[idx] if idx < len(t_labels) else "[Lab]"
        with open(os.path.join(tk_dir, f"{tk} {lbl} - DCCOR Practice.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(f"=== {tk} {lbl}: {spec['title']} ({spec['bp_refs']}) ===\n\n{desc}\n")

    with open(os.path.join(sol_dir, "0. Verify_All.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"=== Verification Commands: {spec['name']} ===\n\n" + "\n".join(spec["verify"]) + "\n")

    q_lines = [f"=== ACTIVE-RECALL QUIZ: {spec['title']} ({spec['bp_refs']}) ===", ""]
    for i, (q, a) in enumerate(spec["quiz"], 1):
        q_lines.append(f"Q{i}: {q}")
        q_lines.append(f"A{i}: {a}")
        q_lines.append("")
    with open(os.path.join(lab_dir, "Quiz.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(q_lines))

    paras = [
        ("p", f"Certification: Cisco 350-601 DCCOR v1.2 | Domain: {spec['domain_dir']} | Blueprint: {spec['bp_refs']}"),
        ("p", f"Official Cert Guide (2nd Ed): {spec['ocg_ref']}"),
        ("p", f"Platform: PNetLab 8.4.6 (https://192.168.1.23) | Estimated RAM: {spec['ram_gb']} GiB | Nodes: {len(spec['nodes'])}"),
        ("h2", "Lab Execution Objectives"),
    ] + [("p", o) for o in spec["objectives"]] + [
        ("h2", "Hands-On Tasks"),
    ] + [("p", f"{tk}: {desc}") for tk, desc in spec["tasks"]] + [
        ("h2", "Verification Commands"),
    ] + [("p", v) for v in spec["verify"]]
    write_docx(os.path.join(lab_dir, "Tasks.docx"), spec["title"], paras)


def phase0_cleanup(root_dir, write_docs=False, fix_all_dc_lab007=False):
    dccor = os.path.join(root_dir, DCCOR_REL)
    stats = {"lab007_swapped": 0, "lab001_moved": 0, "dups_deleted": 0, "vios_to_alpine": 0}

    # 1. Swap missing linux-ubuntu-22.04 -> linux-ubuntu-24.04-server in Lab_007 (preserving exact canvas layout!)
    dc_root = os.path.join(root_dir, "2 - DC - Cert Tracks")
    for dp, _, fns in os.walk(dc_root if fix_all_dc_lab007 else dccor):
        for fn in fns:
            if fn == "Lab_007_Nexus_vPC_Domain_and_Peer_Link_Multi_Chassis_Redundancy.unl":
                fp = os.path.join(dp, fn)
                raw = open(fp, "r", encoding="utf-8").read()
                if 'image="linux-ubuntu-22.04"' in raw:
                    new_raw = raw.replace('image="linux-ubuntu-22.04"', 'image="linux-ubuntu-24.04-server"')
                    ET.fromstring(new_raw)
                    st = os.stat(fp)
                    tmp = fp + f".p0.tmp.{os.getpid()}"
                    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                        f.write(new_raw)
                    try:
                        os.chmod(tmp, st.st_mode & 0o777)
                        if hasattr(os, "chown"):
                            os.chown(tmp, st.st_uid, st.st_gid)
                    except OSError:
                        pass
                    os.replace(tmp, fp)
                    stats["lab007_swapped"] += 1

    # 2. Refresh Lab_006 & Lab_007 companion docs on D: (leaving visual .unl layout 100% untouched!)
    if write_docs:
        l6_dir = os.path.join(dccor, "1-Domain_1_Network", "Lab_006_Nexus_VXLAN_EVPN_Spine_Leaf_Fabric")
        if os.path.isdir(l6_dir):
            write_docx(os.path.join(l6_dir, "Tasks.docx"), "Nexus VXLAN EVPN Spine-Leaf Fabric", [
                ("p", "Certification: 350-601 DCCOR v1.2 | Topic 1.3 | OCG 2nd Ed: Ch 3 | RAM: ~24 GiB (4x nxosv9k-10.6.2.F)"),
                ("p", "PNetLab UI: https://192.168.1.23 (Recommended boot host: Satellite 1)"),
                ("h2", "Objectives"),
                ("p", "1. Verify OSPF UNDERLAY (Area 0.0.0.0) across Spine-1/2 and Leaf-1/2."),
                ("p", "2. Verify BGP AS65000 L2VPN EVPN route-reflector peering on Spine-1/2."),
                ("p", "3. Confirm NVE1 VTEP Lo1 (10.255.1.11/12) & VNIs 10010/10020 (VLAN 10/20)."),
                ("p", "4. Validate Distributed Anycast Gateway 172.16.10.1/24 & 172.16.20.1/24."),
                ("h2", "Verification Commands"),
                ("p", "show ip ospf neighbors | show bgp l2vpn evpn summary | show nve peers | show nve vni | show l2route evpn mac all"),
            ])
            with open(os.path.join(l6_dir, "Quiz.txt"), "w", encoding="utf-8", newline="\n") as f:
                f.write(
                    "=== ACTIVE-RECALL QUIZ: Nexus VXLAN EVPN Spine-Leaf (Topic 1.3) ===\n\n"
                    "Q1: Which BGP address-family advertises MAC/IP reachability in EVPN?\nA1: l2vpn evpn\n\n"
                    "Q2: Which Route Type carries MAC+IP advertisements in BGP EVPN?\nA2: Type-2 (MAC/IP Advertisement Route)\n\n"
                    "Q3: What UDP destination port does VXLAN use?\nA3: UDP 4789\n\n"
                    "Q4: Which interface terminates VXLAN tunnels on NX-OS?\nA4: interface nve1\n\n"
                    "Q5: What enables identical default gateway IP/MAC across all leaves?\nA5: fabric forwarding mode anycast-gateway\n"
                )
        l7_dir = os.path.join(dccor, "1-Domain_1_Network", "Lab_007_Nexus_vPC_Domain_and_Peer_Link_Multi_Chassis_Redundancy")
        if os.path.isdir(l7_dir):
            write_docx(os.path.join(l7_dir, "Tasks.docx"), "Nexus vPC Domain & Peer-Link Multi-Chassis Redundancy", [
                ("p", "Certification: 350-601 DCCOR v1.2 | Topic 1.2 | OCG 2nd Ed: Ch 2 | RAM: ~14 GiB (2x nxosv9k + ubuntu-24.04-server)"),
                ("p", "PNetLab UI: https://192.168.1.23"),
                ("h2", "Objectives"),
                ("p", "1. Verify vPC Domain 10 role election (N9K-A priority 100 primary, N9K-B 200 secondary)."),
                ("p", "2. Confirm peer-keepalive UP over mgmt0 (10.1.0.1/30 <-> 10.1.0.2/30, VRF management)."),
                ("p", "3. Confirm Po1 vPC peer-link UP over Eth1/2 <-> Eth1/2 (LACP active trunk)."),
                ("p", "4. Verify Server-Host (linux-ubuntu-24.04-server) reachability to 172.16.10.1 & 172.16.11.1."),
                ("h2", "Verification Commands"),
                ("p", "show vpc brief | show vpc peer-keepalive | show vpc consistency-parameters global | show port-channel summary"),
            ])
            with open(os.path.join(l7_dir, "Quiz.txt"), "w", encoding="utf-8", newline="\n") as f:
                f.write(
                    "=== ACTIVE-RECALL QUIZ: Nexus vPC Domain & Peer-Link (Topic 1.2) ===\n\n"
                    "Q1: What is the default VRF recommended for vPC peer-keepalive?\nA1: VRF management (via mgmt0)\n\n"
                    "Q2: What prevents split-brain dual-active forwarding if the peer-link fails?\nA2: Peer-keepalive link\n\n"
                    "Q3: What minimum interface type is required for a vPC peer-link?\nA3: L2 Trunk Port-Channel (10G/LACP recommended)\n\n"
                    "Q4: Which command checks Type-1 consistency across vPC peers?\nA4: show vpc consistency-parameters global\n\n"
                    "Q5: What does auto-recovery do after reload when peer is unreachable?\nA5: Brings up vPC member ports after delay if keepalive stays down\n"
                )

    # 3. Option A: Move Lab_001_Automation_Lab_v3 -> 9-Beyond_Official_Syllabus/ & delete Lab_002/Lab_003 outright
    old_d4 = os.path.join(dccor, "4-Domain_4_Automation_and_Artificial_Intelligence")
    beyond = os.path.join(dccor, "9-Beyond_Official_Syllabus")
    os.makedirs(beyond, exist_ok=True)
    src_l1 = os.path.join(old_d4, "Lab_001_Automation_Lab_v3")
    dst_l1 = os.path.join(beyond, "Lab_001_Automation_Lab_v3")
    if os.path.isdir(src_l1):
        if os.path.isdir(dst_l1):
            shutil.rmtree(dst_l1)
        shutil.move(src_l1, dst_l1)
        stats["lab001_moved"] = 1
    for dup_name in ("Lab_002_NDFC_Pod_pod_num", "Lab_003_Automation_Lab_Pod_pod_num"):
        dp_dup = os.path.join(old_d4, dup_name)
        if os.path.isdir(dp_dup):
            shutil.rmtree(dp_dup)
            stats["dups_deleted"] += 1
    if os.path.isdir(old_d4) and not os.listdir(old_d4):
        os.rmdir(old_d4)

    # 4. Fix vios server/MGMT/STORAGE-GW nodes -> linux-alpine-base-3.23.3 in both 9-Beyond_Official_Syllabus reference pods
    alp = NODE_KINDS["alpine"]
    for ref_unl in (
        os.path.join(beyond, "Lab_001_Automation_Lab_v3", "Lab_001_Automation_Lab_v3.unl"),
        os.path.join(beyond, "01_CML_Topology", "01_CML_Topology.unl"),
    ):
        if not os.path.isfile(ref_unl):
            continue
        rt = ET.parse(ref_unl).getroot()
        chg = 0
        for nd in rt.findall(".//node"):
            nm = (nd.get("name") or "").upper()
            tpl = (nd.get("template") or "").lower()
            if tpl == "vios" and (re.search(r"(-SVR|SVR\d|STORAGE-GW|DB-SRV|WEB-SRV|^MGMT$)", nm)):
                nd.set("template", "linux")
                nd.set("image", alp["image"])
                nd.set("ram", alp["ram"])
                nd.set("cpu", alp["cpu"])
                nd.set("cpulimit", alp["cpulimit"])
                nd.set("icon", alp["icon"])
                nd.set("qemu_nic", alp["qemu_nic"])
                nd.set("qemu_options", alp["qemu_options"])
                chg += 1
        if chg:
            xml_out = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(rt, encoding="unicode") + "\n"
            ET.fromstring(xml_out)
            st = os.stat(ref_unl)
            tmp = ref_unl + f".p0.tmp.{os.getpid()}"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(xml_out)
            try:
                os.chmod(tmp, st.st_mode & 0o777)
                if hasattr(os, "chown"):
                    os.chown(tmp, st.st_uid, st.st_gid)
            except OSError:
                pass
            os.replace(tmp, ref_unl)
            stats["vios_to_alpine"] += chg

    if write_docs and os.path.isdir(dst_l1):
        write_docx(os.path.join(dst_l1, "Tasks.docx"), "Automation Lab v3 (Reference Pod — Beyond Official Syllabus)", [
            ("p", "NOTE: Heavy reference pod (39 nodes: 14x nxosv9k-10.6.2.F + 25x linux-alpine-base-3.23.3). Full boot ~96 GiB RAM — start selectively in pods on 64 GB host."),
            ("p", "PNetLab UI: https://192.168.1.23 | All server/MGMT nodes corrected from vios -> linux-alpine-base-3.23.3."),
            ("p", "For daily bootable automation practice (<=15 GiB), use 4-Domain_4_Automation_and_AI Lab_001..Lab_005."),
        ])
    return stats


def write_master_tracker_and_matrix(dccor_dir):
    all_rows = [
        ("1-Domain_1_Network (25%)", "Lab_001_NXOS_OSPFv2_OSPFv3_Underlay", "1.1.a", "12 GiB", "Live NX-OSv9k"),
        ("1-Domain_1_Network (25%)", "Lab_002_NXOS_MP_BGP_IPv4_IPv6_Peering", "1.1.b", "18 GiB", "Live NX-OSv9k"),
        ("1-Domain_1_Network (25%)", "Lab_003_NXOS_PIM_Multicast_Anycast_RP", "1.1.c, 1.5", "19 GiB", "Live NX-OSv9k + Alpine"),
        ("1-Domain_1_Network (25%)", "Lab_004_NXOS_FHRP_HSRP_VRRP_with_vPC", "1.1.d, 1.2", "13 GiB", "Live NX-OSv9k + Alpine"),
        ("1-Domain_1_Network (25%)", "Lab_005_NXOS_RSTP_MST_LACP_Bridge_Assurance", "1.2", "18 GiB", "Live NX-OSv9k"),
        ("1-Domain_1_Network (25%)", "Lab_006_Nexus_VXLAN_EVPN_Spine_Leaf_Fabric", "1.3", "24 GiB", "Live NX-OSv9k"),
        ("1-Domain_1_Network (25%)", "Lab_007_Nexus_vPC_Domain_and_Peer_Link_Multi_Chassis_Redundancy", "1.2", "14 GiB", "Live NX-OSv9k + Ubuntu 24.04"),
        ("1-Domain_1_Network (25%)", "Lab_008_NXOS_SPAN_ERSPAN_NetFlow_Packet_Flow", "1.5, 1.9", "16 GiB", "Live NX-OSv9k + Ubuntu 24.04"),
        ("1-Domain_1_Network (25%)", "Lab_009_NXOS_Config_Mgmt_Rollback_and_Telemetry", "1.8, 1.10", "15 GiB", "Live NX-OSv9k + NetOps"),
        ("1-Domain_1_Network (25%)", "Lab_010_Nexus_Dashboard_OTV_ISSU_and_Cloud_Simulator", "1.3, 1.6, 1.7, 1.11", "2 GiB", "Offline REST/CLI Sim"),
        ("1-Domain_1_Network (25%)", "[EXCLUDED] ACI Fabric Setup / Access / VMM", "1.4.a-c", "N/A", "External ACI VM"),
        ("2-Domain_2_Compute (25%)", "Lab_001_Intersight_REST_API_and_UCS_Profile_Validator", "2.1, 2.2.a-e, 2.3", "2 GiB", "Offline REST/CLI Sim"),
        ("2-Domain_2_Compute (25%)", "Lab_002_UCS_Firmware_Backup_Monitoring_Simulator", "2.4, 2.5, 2.6", "2 GiB", "Offline REST/CLI Sim"),
        ("3-Domain_3_Storage_Network (20%)", "Lab_001_Data_Center_iSCSI_and_NFS_over_NXOS", "3.2", "16 GiB", "Live NX-OSv9k + Ubuntu 24.04"),
        ("3-Domain_3_Storage_Network (20%)", "Lab_002_Fibre_Channel_MDS_CLI_and_Zoning_Simulator", "3.1.a-i, 3.3, 3.4", "2 GiB", "Offline MDS CLI/REST Sim"),
        ("4-Domain_4_Automation_and_AI (15%)", "Lab_001_NXOS_EEM_Scheduler_Bash_GuestShell_OnBox_Python", "4.1.a-c, 4.1.e", "6 GiB", "Live NX-OSv9k"),
        ("4-Domain_4_Automation_and_AI (15%)", "Lab_002_NXOS_NXAPI_REST_JSON_XML_and_Python", "4.1.d, 4.2.b", "8 GiB", "Live NX-OSv9k + NetOps"),
        ("4-Domain_4_Automation_and_AI (15%)", "Lab_003_NXOS_Ansible_and_Terraform_IaC", "4.2.a, 4.2.f", "15 GiB", "Live NX-OSv9k + NetOps"),
        ("4-Domain_4_Automation_and_AI (15%)", "Lab_004_NXOS_POAP_Zero_Touch_Provisioning", "4.2.c", "9 GiB", "Live NX-OSv9k + Ubuntu 24.04"),
        ("4-Domain_4_Automation_and_AI (15%)", "Lab_005_AI_Fabric_RoCEv2_PFC_ECN_Lossless_Ethernet", "4.3", "15 GiB", "Live NX-OSv9k + Soft-RoCE"),
        ("5-Domain_5_Security (15%)", "Lab_001_NXOS_AAA_TACACS_RADIUS_and_RBAC", "5.1.a", "15 GiB", "Live NX-OSv9k + Ubuntu 24.04"),
        ("5-Domain_5_Security (15%)", "Lab_002_NXOS_First_Hop_Security_DHCP_Snoop_DAI_IPSG_CoPP", "5.1.c", "14 GiB", "Live NX-OSv9k + Alpine"),
        ("5-Domain_5_Security (15%)", "Lab_003_NXOS_Keychain_MACsec_and_Compute_Storage_Sec", "5.1.d-e, 5.2.a, 5.3.a-c", "14 GiB", "Live Keychain + Mock Sim"),
        ("5-Domain_5_Security (15%)", "[EXCLUDED] ACI Contracts & Microsegmentation", "5.1.b", "N/A", "External ACI VM"),
        ("9-Beyond_Official_Syllabus", "Lab_001_Automation_Lab_v3 (Reference Pod)", "Ref", "~96 GiB", "Heavy Reference Pod"),
        ("9-Beyond_Official_Syllabus", "01_CML_Topology (Reference Pod)", "Ref", "~26 GiB", "Reference Pod"),
    ]
    pt_lines = [
        "=" * 92,
        "CISCO 350-601 DCCOR v1.2 - COMPLETE 24-LAB CURRICULUM & PROGRESS TRACKER",
        "Platform: PNetLab 8.4.6 (https://192.168.1.23) | ACI (1.4.a-c, 5.1.b): External ACI VM",
        "Curriculum Labs: 22 (<=24 GiB each) | Reference Pods: 2 | Total .unl: 24",
        "=" * 92,
        "",
    ]
    for dom, nm, bp, ram, mode in all_rows:
        mark = "[-]" if "[EXCLUDED]" in nm else "[ ]"
        pt_lines.append(f"  {mark} {dom:<36} | {bp:<20} | {ram:<8} | {mode:<27} | {nm}")
    with open(os.path.join(dccor_dir, "Progress_Tracker.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(pt_lines) + "\n")

    paras = [
        ("p", "Total .unl Labs: 24 (22 Curriculum Labs <=24 GiB + 2 Reference Pods) | ACI 1.4.a-c & 5.1.b: External ACI VM"),
        ("p", "Platform: PNetLab 8.4.6 (https://192.168.1.23) | All images verified present on R9-Master & Satellite 1."),
        ("h2", "Official Blueprint Master Lab Matrix"),
    ] + [("p", f"{dom} | {bp} | {ram} | {mode} | {nm}") for dom, nm, bp, ram, mode in all_rows]
    write_docx(
        os.path.join(dccor_dir, "DCCOR 350-601 v1.2 - Blueprint Master Lab Matrix.docx"),
        "DCCOR 350-601 v1.2 - Blueprint Master Lab Matrix",
        paras,
    )


def build_all(root_dir, write_docs=False, own_www=False):
    p0 = phase0_cleanup(root_dir, write_docs=write_docs, fix_all_dc_lab007=True)
    dccor = os.path.join(root_dir, DCCOR_REL)
    created = 0
    for spec in NEW_LABS:
        lab_dir = os.path.join(dccor, spec["domain_dir"], spec["name"])
        os.makedirs(lab_dir, exist_ok=True)
        unl_p = os.path.join(lab_dir, f"{spec['name']}.unl")
        xml_out = build_unl_xml(spec)
        with open(unl_p, "w", encoding="utf-8", newline="\n") as f:
            f.write(xml_out)
        if write_docs:
            write_lab_companion_docs(lab_dir, spec)
        created += 1

    if write_docs:
        write_master_tracker_and_matrix(dccor)

    if own_www:
        import pwd, grp
        try:
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            for dp, dns, fns in os.walk(dccor):
                os.chown(dp, uid, gid)
                for fn in fns:
                    os.chown(os.path.join(dp, fn), uid, gid)
        except Exception:
            pass

    total_unl = sum(1 for _, _, fns in os.walk(dccor) for fn in fns if fn.endswith(".unl"))
    print(f"DCCOR_BUILD ROOT={root_dir} PHASE0={p0} NEW_LABS_CREATED={created} TOTAL_DCCOR_UNL={total_unl}")


def run_self_test():
    assert len(NEW_LABS) == 20, f"Expected 20 new labs, got {len(NEW_LABS)}"
    with tempfile.TemporaryDirectory() as td:
        for spec in NEW_LABS:
            xml_out = build_unl_xml(spec)
            rt = ET.fromstring(xml_out)
            cids = [c.get("id") for c in rt.findall(".//configs/config")]
            assert len(cids) == len(set(cids)) == len(spec["nodes"]), f"Cfg mismatch in {spec['name']}"
            for n in rt.findall(".//node"):
                assert n.get("image") in {v["image"] for v in NODE_KINDS.values()}
        write_lab_companion_docs(os.path.join(td, "sample"), NEW_LABS[0])
        assert zipfile.is_zipfile(os.path.join(td, "sample", "Tasks.docx"))
    print("[PASS] build-dccor-v12-curriculum.py self-tests passed (20 new labs, XML/hygiene/configs/.docx ok).")


def main():
    ap = argparse.ArgumentParser(description="Build complete 24-lab 350-601 DCCOR v1.2 curriculum")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--write-docs", action="store_true", help="Also generate 1. Base-Config, 2. Tasks, Quiz.txt, Tasks.docx, Matrix & Tracker")
    ap.add_argument("--chown-www", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        run_self_test()
        return
    if not args.root:
        print("Specify --self-test or --root <labs_root>", file=sys.stderr)
        sys.exit(2)
    build_all(args.root, write_docs=args.write_docs, own_www=args.chown_www)


if __name__ == "__main__":
    main()
