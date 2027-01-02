#!/usr/bin/env python3
"""patch-topology-overlays.py — Universal Topology Overlays Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Dark & Light, Standalone or Clustered, Future .deb Releases):
  1. OV-BUG-01: Clear .pnq-ov-panel header & Close(x) button below top-right Undo/Notifications (top >= 58px)
  2. OV-BUG-02: Preserve parallel/ECMP links + physical a_if/b_if in spf_tree, annotate_ospf_rib, trace_bgp, trace_eigrp
  3. OV-BUG-03: Extend canon_if, parse_ospf_if_brief, and parse_route_table for EOS, FRR/Linux, Junos & IPv6
  4. Deploy pnetlab-topology-overlays-enhancements.js (Light-theme contrast, Prefix/VLAN live filter +
     protocol chips, Root refresh button, Paths/Costs summary drawer, Copy MD & Export JSON) with dynamic SHA-8 cache-busters.
     (OV-BUG-04 fresh node reload on panel open is native in 8.4.7.)
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-topology-overlays-enhancements.js")
ACL_DECODE = os.path.join(AZAM_DIR, "overlays", "pnet_acldecode.py")

JS_TOP_MARKER = "/* AZAM-PATCH:OV-TOP */"
CSS_MARKER = "/* AZAM-PATCH:OV-CSS */"
TOPOMAP_MARKER = "# AZAM-PATCH:OV-IF"
ROUTEOV_MARKER = "# AZAM-PATCH:OV-PY"
ROUTEOV_V2_MARKER = "# AZAM-PATCH:OV-PY-V2"
ROUTEOV_V3_MARKER = "# AZAM-PATCH:OV-PY-V3"

TRACE_EIGRP_847_CORE = '''    fwd_dir, fwd_order, role, metric, edge_rd, edge_fd = {}, {}, {}, {}, {}, {}
    lb_edges, backup_dir, infeasible_dir, origin = set(), {}, {}, set()
    notes, offcanvas, visited = [], [], set()

    def _offcanvas(node, iface, nh, r):
        nh = nh or ""
        for o in offcanvas:
            if o["node"] == node and o["iface"] == iface and o["nexthop"] == nh:
                return
        peer = ip2node.get(nh)
        if peer == node:
            peer = None
        offcanvas.append({"node": node, "iface": iface, "kind": _iface_kind(iface),
                          "nexthop": nh, "role": r, "peer": peer})

    queue = [(root, 0)]
    while queue:
        node, hop = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        entry = eigrp_by_node.get(str(node), eigrp_by_node.get(node, {})).get(prefix)
        s_blocks, fs_blocks, nf_blocks, role_blocks = [], [], [], []
        node_fd = entry.get("fd") if entry else None
        if entry:
            if entry.get("connected"):
                origin.add(node)
            s_blocks, fs_blocks, nf_blocks = _eigrp_classify(entry)
            for b in s_blocks:
                role_blocks.append((b, "S"))
            for b in fs_blocks:
                role_blocks.append((b, "FS"))

        def _role_for(iface, nh, peer):
            matches = [(b, role_name) for b, role_name in role_blocks
                       if _same_if(b["iface"], iface)]
            exact = [(b, role_name) for b, role_name in matches
                     if b.get("nexthop") == nh]
            owned = [(b, role_name) for b, role_name in matches
                     if peer is not None and ip2node.get(b.get("nexthop")) == peer]
            selected = exact or owned or matches if len(matches) == 1 else exact or owned
            if selected:
                b, role_name = selected[0]
                return role_name, b["td"]
            return None
        cef = parse_cef(cef_by_node.get(str(node), cef_by_node.get(node, "")))
        if cef["local"] or cef["attached"]:
            origin.add(node)
        fwd_hops = ([(h["iface"], h["ip"]) for h in cef["nexthops"]]
                    or [(b["iface"], b.get("nexthop")) for b in s_blocks])
        fwd_edges = set()
        is_lb = len(fwd_hops) > 1
        for iface, nhip in fwd_hops:
            link = _peer_link(node, iface, nhip)
            if link is None:
                r = _role_for(iface, nhip, ip2node.get(nhip) if nhip else None)
                _offcanvas(node, iface, nhip, r[0] if r else "S")
                continue
            peer, edge_idx = link
            fwd_edges.add(edge_idx)
            if edge_idx not in fwd_dir:
                fwd_dir[edge_idx] = "a2b" if node < peer else "b2a"
                fwd_order[edge_idx] = hop
                r = _role_for(iface, nhip, peer)
                if r:
                    role[edge_idx] = r[0]
                    metric[edge_idx] = r[1]
            if is_lb:
                lb_edges.add(edge_idx)
            if peer not in visited:
                queue.append((peer, hop + 1))
        for b in fs_blocks:
            link = _peer_link(node, b["iface"], b.get("nexthop"))
            if link is None:
                _offcanvas(node, b["iface"], b.get("nexthop"), "FS")
                continue
            peer, edge_idx = link
            if edge_idx in fwd_edges:
                continue
            backup_dir.setdefault(edge_idx, "a2b" if node < peer else "b2a")
            metric.setdefault(edge_idx, b["td"])
            role.setdefault(edge_idx, "FS")
        for b in nf_blocks:
            link = _peer_link(node, b["iface"], b.get("nexthop"))
            if link is None:
                continue
            peer, edge_idx = link
            if edge_idx in fwd_dir or edge_idx in backup_dir:
                continue
            infeasible_dir.setdefault(edge_idx, "a2b" if node < peer else "b2a")
            metric.setdefault(edge_idx, b["td"])
            edge_rd.setdefault(edge_idx, b.get("rd"))
            if node_fd is not None:
                edge_fd.setdefault(edge_idx, node_fd)
            role.setdefault(edge_idx, "X")

    edges = []
    for edge_idx, e in enumerate(adjacencies):
        lo, hi = e["a_node"], e["b_node"]
        a, b = (lo, hi) if lo < hi else (hi, lo)
        a_if, b_if = ((e.get("a_if", ""), e.get("b_if", "")) if lo < hi
                      else (e.get("b_if", ""), e.get("a_if", "")))
        fwd = edge_idx in fwd_dir
        bkp = edge_idx in backup_dir and not fwd
        edges.append({
            "a": a, "b": b,
            "a_if": a_if, "b_if": b_if,
            "forwarding": fwd,
            "backup": bkp,
            "infeasible": edge_idx in infeasible_dir and not fwd and not bkp,
            "role": role.get(edge_idx, ""),
            "lb": edge_idx in lb_edges,
            "order": fwd_order.get(edge_idx),
            "dir": (fwd_dir.get(edge_idx) or backup_dir.get(edge_idx)
                    or infeasible_dir.get(edge_idx)),
            "metric": metric.get(edge_idx),
            "rd": edge_rd.get(edge_idx),
            "fd": edge_fd.get(edge_idx),
        })
    return {"root": root, "prefix": prefix, "edges": edges,
            "loadbalance": bool(lb_edges), "offcanvas": offcanvas,
            "origin": sorted(origin), "notes": notes}'''

TRACE_BGP_847_CORE = '''    path_dir, path_order, ecmp_edges, origin = {}, {}, set(), set()
    visited = set()
    queue = [(root, 0)]
    while queue:
        node, hop = queue.pop(0)
        if node in visited:
            continue
        visited.add(node)
        raw = cef_by_node.get(str(node), cef_by_node.get(node, ""))
        nos = nos_by_node.get(str(node), nos_by_node.get(node, "ios"))
        cef = parse_route(raw) if nos == "nxos" else parse_cef(raw)
        if cef["local"] or cef["attached"]:
            origin.add(node)            # prefix terminates here
        nh = cef["nexthops"]
        is_ecmp = len(nh) > 1
        for h in nh:
            ip = h.get("ip") or ""
            owner = ip2if.get(ip) if ip else None
            if isinstance(owner, dict):
                owner_node, owner_if = owner.get("node"), owner.get("iface")
            elif isinstance(owner, (tuple, list)) and len(owner) >= 2:
                owner_node, owner_if = owner[0], owner[1]
            else:
                owner_node, owner_if = None, None
            peer = ip2node.get(ip) if ip else None
            if peer is None and owner_node is not None:
                peer = owner_node
            iface = canon_if(h.get("iface", ""))
            seg = []
            next_peer = peer
            local_links = _if_links(ifpeer, node, iface) if iface else []
            owner_links = (_if_links(ifpeer, peer, owner_if)
                           if peer is not None and owner_if else [])
            far_link = next((link for link in owner_links if link[0] == node), None)
            local_link = next((link for link in local_links
                               if peer is not None and link[0] == peer), None)
            if local_link:
                local_peer, edge_idx = local_link
                seg = [(node, local_peer, edge_idx)]
                next_peer = local_peer
            elif local_links:
                local_peer, edge_idx = local_links[0]
                seg = [(node, local_peer, edge_idx)]
                next_peer = local_peer
                if len(local_links) > 1:
                    note = ("node %s next-hop %s has no matching neighbour on %s; "
                            "the first link is shown"
                            % (node, ip or "?", iface or "?"))
                    if note not in notes:
                        notes.append(note)
                if peer is not None and local_peer != peer:
                    tail = _select_path(_owner_path(local_peer, peer, owner_links),
                                        ip, owner_links)
                    if tail:
                        seg.extend(tail)
                        next_peer = peer
                    else:
                        notes.append("node %s next-hop %s not reachable across the canvas"
                                     % (node, ip or peer))
            elif far_link and far_link[0] == node:
                seg = [(node, peer, far_link[1])]
            elif peer is not None:
                seg = _select_path(_owner_path(node, peer, owner_links),
                                   ip, owner_links)
            if not seg:
                if peer is not None:
                    notes.append("node %s next-hop %s not reachable across the canvas"
                                 % (node, ip or peer))
                else:
                    notes.append("node %s forwards %s to a next-hop not on the canvas"
                                 % (node, iface or ip or "?"))
                continue
            for (x, y, edge_idx) in seg:
                if edge_idx not in path_dir:
                    path_dir[edge_idx] = "a2b" if x < y else "b2a"
                    path_order[edge_idx] = hop
                if is_ecmp:
                    ecmp_edges.add(edge_idx)
            if next_peer not in visited:
                queue.append((next_peer, hop + 1))

    edges = []
    for edge_idx, e in enumerate(adjacencies):
        lo, hi = e["a_node"], e["b_node"]
        a, b = (lo, hi) if lo < hi else (hi, lo)
        a_if, b_if = ((e.get("a_if", ""), e.get("b_if", "")) if lo < hi
                      else (e.get("b_if", ""), e.get("a_if", "")))
        edges.append({"a": a, "b": b, "a_if": a_if, "b_if": b_if,
                      "in_path": edge_idx in path_dir,
                      "order": path_order.get(edge_idx), "dir": path_dir.get(edge_idx),
                      "ecmp": edge_idx in ecmp_edges})
    return {"root": root, "prefix": prefix, "edges": edges,
            "origin": sorted(origin), "notes": notes}'''


def log(msg, tag="INFO"):
    print(f"[{tag}] {msg}")


def _fix_perms(path, mode=0o644):
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            import grp, pwd
            uid = pwd.getpwnam("www-data").pw_uid
            gid = grp.getgrnam("www-data").gr_gid
            os.chown(path, uid, gid)
        except Exception:
            pass
    os.chmod(path, mode)


def _atomic_write_text(path, content, mode=0o644, www_chown=True):
    parent = os.path.dirname(path) or "."
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, f".{os.path.basename(path)}.tmp.{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(content.replace("\r\n", "\n"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    if www_chown:
        _fix_perms(path, mode)


def _file_ver(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(65536), b""):
            h.update(blk)
    return "azam-" + h.hexdigest()[:8]


def _backup(path):
    bak = path + ".orig"
    if not os.path.exists(bak) and os.path.isfile(path):
        shutil.copy2(path, bak)
        log(f"Created backup: {bak}", "BACKUP")


def _rp(root, abs_path):
    if root == "/":
        return abs_path
    return os.path.join(root, abs_path.lstrip("/").replace("/", os.sep))


def patch_lab_shell(root="/", dry_run=False, check_mode=False):
    """Adjust .pnq-ov-panel top clearance below top-right bars (OV-BUG-04 fresh reload is native in 8.4.7)."""
    bundles = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not bundles:
        return True

    top_re = re.compile(
        r"(\.pnq-ov-panel\.[A-Za-z0-9_-]+\s*\{\s*position:absolute;\s*top:)12px;(right:12px;\s*width:300px;\s*max-height:calc\(100%\s*-\s*)24px(\);)"
    )

    all_ok = True
    for bpath in bundles:
        fname = os.path.basename(bpath)
        with open(bpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        if JS_TOP_MARKER in content:
            log(f"{fname}: Topology Overlays clearance patch present.", "FIXED")
            continue

        m_top = top_re.search(content)
        if not m_top:
            log(f"{fname}: Could not locate .pnq-ov-panel top:12px rule (--check failed).", "WARN")
            all_ok = False
            continue
        new_content = top_re.sub(
            rf"{JS_TOP_MARKER}\g<1>58px;\g<2>70px\g<3>",
            content,
            count=1,
        )

        if check_mode:
            log(f"{fname}: Needs Topology Overlays clearance patch (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{fname}: Would patch Topology Overlays top clearance.", "INFO")
            continue

        _backup(bpath)
        _atomic_write_text(bpath, new_content)
        log(f"{fname}: Patched Topology Overlays clearance.", "APPLIED")

    return all_ok


def patch_css(root="/", dry_run=False, check_mode=False):
    """Add .pnq-ov-panel header clearance & Light-theme contrast tokens to pnetlab-topology-overlay.css."""
    css_files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not css_files:
        return True

    add_css = (
        f"\n{CSS_MARKER}\n"
        ".pnq-ov-panel:not([data-pnq-dragged=\"1\"]):not(.pnq-ov-max) { top: 58px !important; max-height: calc(100vh - 82px) !important; z-index: 960 !important; }\n"
        "body:not(.pnq-dark) .pnq-ov-panel, .pnq-theme-light .pnq-ov-panel { background: var(--pnq-panel-bg, #ffffff); color: var(--pnq-panel-fg, #1f2328); border-color: var(--pnq-panel-border, #cbd5e1); }\n"
        "body:not(.pnq-dark) .pnq-ov-p-off, body:not(.pnq-dark) .pnq-ov-p-reason, .pnq-theme-light .pnq-ov-p-off, .pnq-theme-light .pnq-ov-p-reason { color: #9a5b00; }\n"
    )

    all_ok = True
    for cpath in css_files:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if CSS_MARKER in content and "var(--pnq-panel-bg, #ffffff)" in content:
            log("pnetlab-topology-overlay.css: OV clearance & Light CSS present.", "FIXED")
            continue
        if CSS_MARKER in content:
            content = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", content)
        if check_mode:
            log("pnetlab-topology-overlay.css: Missing OV CSS overrides (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log("pnetlab-topology-overlay.css: Would append OV clearance & Light CSS.", "INFO")
            continue
        _backup(cpath)
        _atomic_write_text(cpath, content + add_css)
        log("pnetlab-topology-overlay.css: Patched OV clearance & Light CSS.", "APPLIED")
    return all_ok


def patch_frontend_enhancements(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-topology-overlays-enhancements.js + dynamic SHA-8 cache-busters into themes/*/index.html."""
    if not os.path.isfile(ENH_OVERLAY):
        log(f"Missing overlay JS: {ENH_OVERLAY}", "WARN")
        return False

    theme_dirs = sorted(
        d for d in glob.glob(_rp(root, "/opt/unetlab/html/themes/*"))
        if os.path.isdir(d) and os.path.isdir(os.path.join(d, "islands", "js"))
    )
    if not theme_dirs:
        return True

    with open(ENH_OVERLAY, "r", encoding="utf-8") as f:
        src_js = f.read()
    enh_ver = _file_ver(ENH_OVERLAY)

    all_ok = True
    for tdir in theme_dirs:
        theme = os.path.basename(tdir)
        dst_js = os.path.join(tdir, "js", "pnetlab-topology-overlays-enhancements.js")
        js_ok = os.path.isfile(dst_js) and open(dst_js, "r", encoding="utf-8", errors="replace").read() == src_js
        if not js_ok:
            if check_mode:
                log(f"{theme}: pnetlab-topology-overlays-enhancements.js out of date (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log(f"{theme}: Would sync pnetlab-topology-overlays-enhancements.js.", "INFO")
            else:
                _atomic_write_text(dst_js, src_js)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{theme}/js/pnetlab-topology-overlays-enhancements.js synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            with open(idx, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()

            ls_files = sorted(
                p for p in glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))
                if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
            )
            ls_vers = {os.path.basename(p): _file_ver(p) for p in ls_files}
            css_file = os.path.join(tdir, "css", "pnetlab-topology-overlay.css")
            css_ver = _file_ver(css_file) if os.path.isfile(css_file) else enh_ver

            new_html = re.sub(
                r'(src=["\']/themes/[^/"\'\s>]+/islands/js/)(lab-shell\.[A-Za-z0-9_-]+\.js)(?:\?v=[^"\'\s<>]+)?',
                lambda m: f"{m.group(1)}{m.group(2)}?v={ls_vers.get(m.group(2), enh_ver)}",
                html,
            )
            new_html = re.sub(
                r'(pnetlab-topology-overlay\.css)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={css_ver}',
                new_html,
            )
            tag = f'<script src="/themes/{theme}/js/pnetlab-topology-overlays-enhancements.js?v={enh_ver}"></script>'
            if "pnetlab-topology-overlays-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-topology-overlays-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: Overlay script or cache-buster drift (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: Would update OV enhancements tag & cache-busters.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: Registered OV enhancements script (?v={enh_ver}).", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: OV enhancements script present.", "FIXED")
    return all_ok


def patch_topomap(root="/", dry_run=False, check_mode=False):
    """Extend canon_if() in pnet_topomap.py for Junos (ge-/xe-/et-/ae) and Linux/FRR (eth/ens/eno/enp/swp) while keeping NX-OS Eth1/1 -> Et1/1."""
    tpath = _rp(root, "/opt/unetlab/scripts/pnet_topomap.py")
    if not os.path.isfile(tpath):
        return True
    with open(tpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if TOPOMAP_MARKER in src:
        log("pnet_topomap.py already contains Junos/FRR/Linux canon_if extensions.", "FIXED")
        return True
    if check_mode:
        log("pnet_topomap.py needs canon_if extensions (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_topomap.py canon_if for Junos/FRR/Linux.", "INFO")
        return True

    old_block = (
        '    if low.startswith("eth") and not low.startswith("ethernet"):\n'
        '        s = "Ethernet" + s[3:].strip()\n'
        '        low = s.lower().replace(" ", "")'
    )
    new_block = (
        f'    {TOPOMAP_MARKER}\n'
        '    if low.startswith("eth") and not low.startswith("ethernet") and "/" in low:\n'
        '        s = "Ethernet" + s[3:].strip()\n'
        '        low = s.lower().replace(" ", "")\n'
        '    elif re.match(r"^(?:ge|xe|et)-\\d+/", low) or re.match(r"^(?:ens|eno|enp|swp|eth)\\d+$", low) or re.match(r"^ae\\d+(?:\\.\\d+)?$", low):\n'
        '        return low'
    )
    if old_block not in src:
        log("pnet_topomap.py canon_if pattern mismatch (--check failed).", "WARN")
        return False

    new_src = src.replace(old_block, new_block, 1)
    # Add unit assertions in _selftest of pnet_topomap.py
    st_anchor = '    assert topo["nodes"][0]["id"] == 1'
    st_extra = (
        st_anchor
        + '\n    assert canon_if("ge-0/0/1") == "ge-0/0/1" and canon_if("eth0") == "eth0" and canon_if("Eth1/1") == "Et1/1" and canon_if("GigabitEthernet0/1.20") == "Gi0/1.20"'
    )
    if st_anchor in new_src and 'canon_if("ge-0/0/1")' not in new_src:
        new_src = new_src.replace(st_anchor, st_extra, 1)

    _backup(tpath)
    _atomic_write_text(tpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_topomap.py canon_if cleanly.", "APPLIED")
    return True


def patch_routeoverlay(root="/", dry_run=False, check_mode=False):
    """Upgrade pnet_routeoverlay.py: physical parallel-link ECMP preservation + a_if/b_if + EOS/FRR/IPv6 parsers."""
    rpath = _rp(root, "/opt/unetlab/scripts/pnet_routeoverlay.py")
    if not os.path.isfile(rpath):
        return True
    with open(rpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if ROUTEOV_MARKER in src:
        new_up = src
        reasons = []
        # Repair broken legacy trace_bgp overwrite (8.4.7 _bfs_path returns 3-tuples & ifpeer values are lists)
        broken_bgp_re = re.compile(
            r"    path_dir, path_order, ecmp_links, origin = \{\}, \{\}, set\(\), set\(\).*?\"origin\": sorted\(origin\), \"notes\": notes\}",
            re.DOTALL,
        )
        if "for idx_seg, (x, y) in enumerate(seg):" in new_up and "_select_path(" in new_up:
            orig_core = TRACE_BGP_847_CORE
            if os.path.isfile(rpath + ".orig"):
                orig_src = open(rpath + ".orig", "r", encoding="utf-8", errors="replace").read()
                m_orig = re.search(
                    r"    path_dir, path_order, ecmp_edges, origin = \{\}, \{\}, set\(\), set\(\).*?\"origin\": sorted\(origin\), \"notes\": notes\}",
                    orig_src,
                    re.DOTALL,
                )
                if m_orig:
                    orig_core = m_orig.group(0)
            if broken_bgp_re.search(new_up):
                new_up = broken_bgp_re.sub(lambda _: orig_core, new_up, count=1)
                reasons.append("restored 8.4.7 trace_bgp()")
        # Upgrade hosts patched with v1 parse_route_table to support glued FRR codes (B>*i / O>*i).
        old_mi = (
            '        mi = re.match(\n'
            '            r"^([A-Z][A-Z0-9*> ]{0,6}?)\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}/\\d{1,3})(?:\\s|$|\\[)",\n'
            '            s,\n'
            '        )'
        )
        new_mi = (
            '        mi = re.match(\n'
            '            r"^([A-Z][A-Z0-9*>ie ]{0,6}?)(?:\\s+|(?=\\d|[0-9a-fA-F:]*:))(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}/\\d{1,3})(?:\\s|$|\\[)",\n'
            '            s,\n'
            '        )'
        )
        if old_mi in new_up:
            new_up = new_up.replace(old_mi, new_mi, 1)
            reasons.append("glued B>*i/O>*i")
        # Repair broken legacy trace_eigrp overwrite (8.4.7 ifpeer values are lists of (peer, edge_idx))
        broken_eig_re = re.compile(
            r"    fwd_dir, fwd_order, role, metric, edge_rd, edge_fd = \{\}, \{\}, \{\}, \{\}, \{\}, \{\}.*?\"origin\": sorted\(origin\), \"notes\": notes\}",
            re.DOTALL,
        )
        if "lb_links, backup_dir, infeasible_dir" in new_up and "_peer_link(" in new_up:
            orig_eig = TRACE_EIGRP_847_CORE
            if os.path.isfile(rpath + ".orig"):
                orig_src2 = open(rpath + ".orig", "r", encoding="utf-8", errors="replace").read()
                m_oeig = broken_eig_re.search(orig_src2)
                if m_oeig and "lb_edges" in m_oeig.group(0):
                    orig_eig = m_oeig.group(0)
            if broken_eig_re.search(new_up):
                new_up = broken_eig_re.sub(lambda _: orig_eig, new_up, count=1)
                reasons.append("restored 8.4.7 trace_eigrp()")
        if ROUTEOV_V2_MARKER not in new_up:
            new_up = new_up.replace(ROUTEOV_MARKER, f"{ROUTEOV_MARKER}\n    {ROUTEOV_V2_MARKER}", 1)
            reasons.append("OV-PY-V2 marker")
        if ROUTEOV_V3_MARKER not in new_up:
            new_up = new_up.replace(ROUTEOV_V2_MARKER, f"{ROUTEOV_V2_MARKER}\n    {ROUTEOV_V3_MARKER}", 1)
            reasons.append("OV-PY-V3 marker")
        if new_up != src:
            if check_mode:
                log(f"pnet_routeoverlay.py needs upgrade ({', '.join(reasons)}) (--check failed).", "WARN")
                return False
            if dry_run:
                log(f"Would upgrade pnet_routeoverlay.py ({', '.join(reasons)}).", "INFO")
                return True
            _atomic_write_text(rpath, new_up, mode=0o755, www_chown=False)
            log(f"Upgraded pnet_routeoverlay.py ({', '.join(reasons)}).", "APPLIED")
            return True
        log("pnet_routeoverlay.py already contains parallel-link & EOS/FRR/IPv6 overlay fixes (v3).", "FIXED")
        return True
    if check_mode:
        log("pnet_routeoverlay.py needs parallel-link & EOS/FRR/IPv6 fixes (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_routeoverlay.py (parallel ECMP + EOS/FRR/IPv6).", "INFO")
        return True

    new_src = src

    # 1. Extend parse_ospf_if_brief for Arista EOS (Interface Instance VRF Area IP Cost State Nbrs) and FRR/OSPFv3
    p_ospf_re = re.compile(
        r"def parse_ospf_if_brief\(raw\):.*?return out",
        re.DOTALL,
    )
    new_parse_ospf = f'''def parse_ospf_if_brief(raw):
    """{ROUTEOV_MARKER}
    {ROUTEOV_V2_MARKER}
    {ROUTEOV_V3_MARKER} -> {{canon_if: {{"cost": int, "area": str, "state": str, "nbrs": str}}}}.
    Handles IOS, NX-OS, Arista EOS (with VRF column), FRR/Linux & OSPFv3 rows."""
    out = {{}}
    for ln in (raw or "").splitlines():
        toks = ln.split()
        if len(toks) < 5:
            continue
        low0 = toks[0].lower()
        if low0.startswith("interface") or low0 in ("ospf", "total", "vrf", "area"):
            continue
        # Arista EOS layout: Ethernet1  10  default  0.0.0.0  10.1.12.1/30  10  P2P  1
        if len(toks) >= 7 and toks[1].isdigit() and not toks[2].isdigit() and ("." in toks[3] or toks[3].isdigit()) and ("/" in toks[4] or re.match(r"\\d+\\.\\d+\\.\\d+\\.\\d+$", toks[4])) and toks[5].isdigit():
            out[canon_if(toks[0])] = {{
                "cost": int(toks[5]), "area": toks[3],
                "state": toks[6] if 6 < len(toks) else "",
                "nbrs": toks[7] if 7 < len(toks) else "",
            }}
            continue
        # FRR / Linux brief or IPv6 OSPFv3: eth0  0.0.0.0  10.1.12.1/30  10  DR/P2P  1
        if not toks[1].isdigit() and ("." in toks[1] or toks[1].isdigit()):
            ci = 3 if len(toks) > 4 and ("/" in toks[2] or ":" in toks[2] or re.match(r"\\d+\\.\\d+\\.\\d+\\.\\d+$", toks[2])) and toks[3].isdigit() else (2 if len(toks) > 3 and toks[2].isdigit() else -1)
            if ci > 0:
                out[canon_if(toks[0])] = {{
                    "cost": int(toks[ci]), "area": toks[1],
                    "state": toks[ci + 1] if ci + 1 < len(toks) else "",
                    "nbrs": toks[ci + 2] if ci + 2 < len(toks) else "",
                }}
                continue
        if not toks[1].isdigit():
            continue
        if "/" in toks[3] or re.match(r"\\d{{1,3}}(?:\\.\\d{{1,3}}){{3}}$", toks[3]):
            ci = 4
        elif toks[3].isdigit():
            ci = 3
        else:
            continue
        if ci >= len(toks) or not toks[ci].isdigit():
            continue
        out[canon_if(toks[0])] = {{
            "cost": int(toks[ci]), "area": toks[2],
            "state": toks[ci + 1] if ci + 1 < len(toks) else "",
            "nbrs": toks[ci + 2] if ci + 2 < len(toks) else "",
        }}
    return out'''
    if not p_ospf_re.search(new_src):
        log("Could not match parse_ospf_if_brief in pnet_routeoverlay.py", "WARN")
        return False
    new_src = p_ospf_re.sub(lambda _: new_parse_ospf, new_src, count=1)

    # 2. Preserve per-link directed min-cost in _edge_costs + expose _edge_costs_links, and upgrade spf_tree()
    ec_re = re.compile(
        r"def _edge_costs\(adjacencies, if_cost_by_node\):.*?return directed, notes",
        re.DOTALL,
    )
    new_ec = '''def _link_key_pair(e):
    a, b = e["a_node"], e["b_node"]
    if a <= b:
        return a, b, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
    return b, a, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", ""))


def _edge_costs_links(adjacencies, if_cost_by_node):
    """Per-physical-link directed cost map + aggregated node-pair minimum directed cost."""
    directed, link_costs, notes = {}, {}, []
    _cost = lambda c: (c["cost"] if isinstance(c, dict) else c)
    no_ospf = lambda n: not if_cost_by_node.get(n)
    for e in adjacencies:
        a, b = e["a_node"], e["b_node"]
        a_if, b_if = canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
        ca = if_cost_by_node.get(a, {}).get(a_if) or if_cost_by_node.get(a, {}).get(e.get("a_if", ""))
        cb = if_cost_by_node.get(b, {}).get(b_if) or if_cost_by_node.get(b, {}).get(e.get("b_if", ""))
        noadj = False
        if ca is not None and not _if_has_adj(ca):
            notes.append("link %s-%s: %s has an OSPF cost but 0 adjacencies (no OSPF neighbour) — excluded from SPF" % (a, b, e.get("a_if")))
            ca, noadj = None, True
        if cb is not None and not _if_has_adj(cb):
            notes.append("link %s-%s: %s has an OSPF cost but 0 adjacencies (no OSPF neighbour) — excluded from SPF" % (a, b, e.get("b_if")))
            cb, noadj = None, True
        if ca is not None and cb is None and no_ospf(b):
            cab = _cost(ca)
            link_costs[(a, b, a_if, b_if)] = cab
            link_costs[(b, a, b_if, a_if)] = 0
            if (a, b) not in directed or cab < directed[(a, b)]:
                directed[(a, b)] = cab
            if (b, a) not in directed or 0 < directed[(b, a)]:
                directed[(b, a)] = 0
            continue
        if cb is not None and ca is None and no_ospf(a):
            cba = _cost(cb)
            link_costs[(b, a, b_if, a_if)] = cba
            link_costs[(a, b, a_if, b_if)] = 0
            if (b, a) not in directed or cba < directed[(b, a)]:
                directed[(b, a)] = cba
            if (a, b) not in directed or 0 < directed[(a, b)]:
                directed[(a, b)] = 0
            continue
        if (ca is None or cb is None) and not noadj:
            notes.append("link %s-%s: OSPF cost missing (%s/%s) — not in SPF graph" % (a, b, e.get("a_if"), e.get("b_if")))
        if ca is not None:
            cab = _cost(ca)
            link_costs[(a, b, a_if, b_if)] = cab
            if (a, b) not in directed or cab < directed[(a, b)]:
                directed[(a, b)] = cab
        if cb is not None:
            cba = _cost(cb)
            link_costs[(b, a, b_if, a_if)] = cba
            if (b, a) not in directed or cba < directed[(b, a)]:
                directed[(b, a)] = cba
    return directed, link_costs, notes


def _edge_costs(adjacencies, if_cost_by_node):
    """Directed cost map from CDP adjacencies + per-interface OSPF cost."""
    directed, _, notes = _edge_costs_links(adjacencies, if_cost_by_node)
    return directed, notes'''
    if not ec_re.search(new_src):
        log("Could not match _edge_costs in pnet_routeoverlay.py", "WARN")
        return False
    new_src = ec_re.sub(lambda _: new_ec, new_src, count=1)

    spf_re = re.compile(
        r"def spf_tree\(nodes, adjacencies, if_cost_by_node, root\):.*?\"unreachable\": unreachable, \"notes\": notes\}",
        re.DOTALL,
    )
    new_spf = '''def spf_tree(nodes, adjacencies, if_cost_by_node, root):
    """Dijkstra from `root` preserving parallel/ECMP physical links with a_if/b_if."""
    root = int(root)
    directed, link_costs, notes = _edge_costs_links(adjacencies, if_cost_by_node)

    adj = {}
    for e in adjacencies:
        a, b = e["a_node"], e["b_node"]
        a_if, b_if = canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))
        if (a, b, a_if, b_if) in link_costs and (b, a, b_if, a_if) in link_costs:
            adj.setdefault(a, []).append((b, link_costs[(a, b, a_if, b_if)]))
            adj.setdefault(b, []).append((a, link_costs[(b, a, b_if, a_if)]))

    node_ids = {int(n["id"]) for n in (nodes or [])}
    node_ids |= {e["a_node"] for e in adjacencies} | {e["b_node"] for e in adjacencies}

    INF = float("inf")
    dist = {n: INF for n in node_ids}
    dist[root] = 0
    parents = {n: set() for n in node_ids}
    pq = [(0, root)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        for v, w in adj.get(u, []):
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                parents[v] = {u}
                heapq.heappush(pq, (nd, v))
            elif nd == dist[v]:
                parents[v].add(u)

    tree_dir = {}
    tree_ecmp = set()
    # Count how many physical links realize each shortest (p -> child) hop
    sp_link_counts = {}
    for child, preds in parents.items():
        if child == root or not preds:
            continue
        for p in preds:
            best_w = directed.get((p, child))
            cnt = sum(
                1 for e in adjacencies
                if ((e["a_node"] == p and e["b_node"] == child and link_costs.get((p, child, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", "")))) == best_w and (child, p, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", ""))) in link_costs)
                    or (e["b_node"] == p and e["a_node"] == child and link_costs.get((p, child, canon_if(e.get("b_if", "")), canon_if(e.get("a_if", "")))) == best_w and (child, p, canon_if(e.get("a_if", "")), canon_if(e.get("b_if", ""))) in link_costs))
            )
            sp_link_counts[(p, child)] = max(1, cnt)
        total_hops_to_child = sum(sp_link_counts.get((p, child), 1) for p in preds)
        is_ecmp_child = len(preds) > 1 or total_hops_to_child > 1
        for p in preds:
            a, b = (p, child) if p < child else (child, p)
            tree_dir[(a, b)] = "a2b" if p < child else "b2a"
            if is_ecmp_child:
                tree_ecmp.add((a, b))

    edges, seen = [], set()
    for e in adjacencies:
        a, b, a_if, b_if = _link_key_pair(e)
        k = (a, b, a_if, b_if)
        if k in seen:
            continue
        seen.add(k)
        c_ab = link_costs.get((a, b, a_if, b_if))
        c_ba = link_costs.get((b, a, b_if, a_if))
        td = tree_dir.get((a, b))
        in_tree = False
        if td == "a2b" and c_ab is not None and c_ba is not None and c_ab == directed.get((a, b)):
            in_tree = True
        elif td == "b2a" and c_ba is not None and c_ab is not None and c_ba == directed.get((b, a)):
            in_tree = True
        edges.append({
            "a": a, "b": b,
            "a_if": a_if, "b_if": b_if,
            "cost_ab": c_ab,
            "cost_ba": c_ba,
            "in_tree": in_tree,
            "ecmp": in_tree and ((a, b) in tree_ecmp),
            "dir": td if in_tree else None,
        })

    in_graph = set(adj.keys())
    unreachable = sorted(n for n in node_ids if n != root and n in in_graph and dist[n] == INF)
    return {"root": root, "edges": edges,
            "dist": {str(k): (None if v == INF else v) for k, v in dist.items()},
            "unreachable": unreachable, "notes": notes}'''
    if not spf_re.search(new_src):
        log("Could not match spf_tree in pnet_routeoverlay.py", "WARN")
        return False
    new_src = spf_re.sub(lambda _: new_spf, new_src, count=1)

    # 3. Update annotate_ospf_rib to resolve interface per physical edge (matching a_if/b_if when present)
    ann_re = re.compile(
        r"rif = None\s*\n\s*for adj in adjacencies:\s*\n\s*if \{adj\[\"a_node\"\], adj\[\"b_node\"\]\} == \{a, b\}:\s*\n\s*rif = adj\[\"a_if\"\] if adj\[\"a_node\"\] == root else adj\[\"b_if\"\]\s*\n\s*break"
    )
    new_ann = (
        'rif = (e.get("a_if") if root == a else e.get("b_if")) or None\n'
        '        if rif is None:\n'
        '            for adj in adjacencies:\n'
        '                if {adj["a_node"], adj["b_node"]} == {a, b}:\n'
        '                    rif = adj["a_if"] if adj["a_node"] == root else adj["b_if"]\n'
        '                    break'
    )
    if ann_re.search(new_src):
        new_src = ann_re.sub(lambda _: new_ann, new_src, count=1)
    elif re.search(r'rif\s*=\s*e\.get\("a_if"\)\s+if\s+root\s*==\s*a\s+else\s+e\.get\("b_if"\)\s*\n\s*if\s+(?:not\s+rif|rif\s+is\s+None):', new_src):
        # 8.4.7resolute1 already resolves per-edge a_if/b_if before falling back to adjacencies.
        pass
    else:
        log("Could not match annotate_ospf_rib loop in pnet_routeoverlay.py", "WARN")
        return False

    # 4. Extend parse_route_table for FRR/EOS (e.g. O>* 10.0.0.0/24 [110/20] via ...) & IPv6 prefixes
    prt_re = re.compile(
        r"def parse_route_table\(raw\):.*?return out",
        re.DOTALL,
    )
    new_prt = '''def parse_route_table(raw):
    """Show ip route / show ipv6 route (IOS, NX-OS, EOS, FRR) -> [{prefix, proto, via}]."""
    out, seen, cur = [], set(), None
    for ln in (raw or "").splitlines():
        s = ln.rstrip()
        m = re.match(r"^(\\d{1,3}(?:\\.\\d{1,3}){3}/\\d{1,2}|[0-9a-fA-F:]*:[0-9a-fA-F:]*/\\d{1,3}),\\s+ubest", s)
        if m:
            cur = m.group(1)
            if cur not in seen:
                seen.add(cur); out.append({"prefix": cur, "proto": "", "via": ""})
            continue
        if cur:
            mv = re.match(r"\\s*\\*via\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]*)[, ].*?,\\s*([a-z][\\w-]*)\\b", s)
            if mv:
                for r in out:
                    if r["prefix"] == cur and not r["proto"]:
                        r["proto"] = mv.group(2); r["via"] = mv.group(1)
                        break
                continue
        # IOS / FRR / EOS: e.g. "O>* 10.0.0.0/24 [110/20]" or glued "B>*i10.0.0.0/24" / "O>*i2001:db8::/32"
        mi = re.match(
            r"^([A-Z][A-Z0-9*>ie ]{0,6}?)(?:\\s+|(?=\\d|[0-9a-fA-F:]*:))(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}/\\d{1,3})(?:\\s|$|\\[)",
            s,
        )
        if mi and mi.group(1).strip() not in ("VRF", "Codes", "Gateway"):
            pfx = mi.group(2)
            if pfx not in seen:
                seen.add(pfx)
                vh = re.search(r"via\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+)", s)
                out.append({"prefix": pfx, "proto": mi.group(1).strip().replace(">", "").replace("*", "").strip() or mi.group(1).strip(),
                            "via": vh.group(1) if vh else ""})
    return out'''
    if not prt_re.search(new_src):
        log("Could not match parse_route_table in pnet_routeoverlay.py", "WARN")
        return False
    new_src = prt_re.sub(lambda _: new_prt, new_src, count=1)

    # 5. Preserve stock 8.4.7 trace_bgp() (already implements 3-tuple edge_idx, _owner_path, _select_path & a_if/b_if)
    if "_select_path(" not in new_src or "for (x, y, edge_idx) in seg:" not in new_src:
        log("pnet_routeoverlay.py trace_bgp() does not match expected 8.4.7 edge_idx implementation; skipping overwrite.", "WARN")
        return False

    # 6. Preserve stock 8.4.7 trace_eigrp() (already uses edge_idx, _peer_link, _role_for & a_if/b_if)
    if "_peer_link(" not in new_src or "lb_edges" not in new_src:
        log("pnet_routeoverlay.py trace_eigrp() does not match expected 8.4.7 edge_idx implementation; skipping overwrite.", "WARN")
        return False

    # 7. Append self-tests for parallel ECMP + EOS/FRR/IPv6 parsers inside _selftest()
    st_end = '    print("PASS" if ok else "FAILED")'
    st_tests = '''    # Parallel OSPF ECMP & non-ECMP differentiation + a_if/b_if preservation
    padj = [
        {"a_node": 1, "a_if": "Gi0/1", "b_node": 2, "b_if": "Gi0/1"},
        {"a_node": 1, "a_if": "Gi0/2", "b_node": 2, "b_if": "Gi0/2"},
    ]
    pcosts = {1: {"Gi0/1": {"cost": 10, "nbrs": "1"}, "Gi0/2": {"cost": 10, "nbrs": "1"}},
              2: {"Gi0/1": {"cost": 10, "nbrs": "1"}, "Gi0/2": {"cost": 10, "nbrs": "1"}}}
    pspf = spf_tree([{"id": 1}, {"id": 2}], padj, pcosts, root=1)
    check(len(pspf["edges"]) == 2 and all(e["in_tree"] and e["ecmp"] and e.get("a_if") for e in pspf["edges"]),
          "parallel OSPF ECMP keeps both physical links lit with a_if/b_if")
    pcosts[1]["Gi0/2"]["cost"] = 100
    pcosts[2]["Gi0/2"]["cost"] = 100
    pspf2 = spf_tree([{"id": 1}, {"id": 2}], padj, pcosts, root=1)
    e_g1 = [e for e in pspf2["edges"] if e.get("a_if") == "Gi0/1"][0]
    e_g2 = [e for e in pspf2["edges"] if e.get("a_if") == "Gi0/2"][0]
    check(e_g1["in_tree"] and not e_g2["in_tree"], "parallel OSPF non-ECMP keeps higher-cost link off-tree")
    # Arista EOS & FRR + IPv6 parsers
    eos_brief = "Interface  Instance  VRF  Area  IP Address  Cost  State  Neighbors\\nEthernet1  10  default  0.0.0.0  10.1.12.1/30  15  P2P  1\\n"
    ep = parse_ospf_if_brief(eos_brief)
    check(ep.get("Et1", {}).get("cost") == 15, "parse_ospf_if_brief parses Arista EOS with VRF column")
    frr_rt = "O>* 10.9.9.0/24 [110/20] via 10.1.12.2, eth0\\nO>* 2001:db8:1::/64 [110/20] via fe80::2, eth0\\n"
    frrp = parse_route_table(frr_rt)
    check(len(frrp) == 2 and frrp[1]["prefix"] == "2001:db8:1::/64", "parse_route_table parses FRR + IPv6 prefixes")
''' + st_end
    if st_end not in new_src:
        log("Could not locate _selftest end in pnet_routeoverlay.py", "WARN")
        return False
    new_src = new_src.replace(st_end, st_tests, 1)

    _backup(rpath)
    _atomic_write_text(rpath, new_src, mode=0o755, www_chown=False)
    log("Upgraded pnet_routeoverlay.py (parallel ECMP + EOS/FRR/IPv6 parsers).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    n = 0
    # Marker-scoped rollback for shared index.html, pnetlab-topology-overlay.css, and lab-shell.*.js
    for idx_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html"))):
        txt = open(idx_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(r'\n?[ \t]*<script[^>]+src=["\'][^"\']*pnetlab-topology-overlays-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>', "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(idx_p, nt, mode=0o644)
        if nt != txt:
            n += 1
    for css_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-topology-overlay.css"))):
        txt = open(css_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(css_p, nt, mode=0o644)
        if nt != txt:
            n += 1
    for bpath in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"))):
        if bpath.endswith((".orig", ".tmp", ".bak")):
            continue
        txt = open(bpath, "r", encoding="utf-8", errors="replace").read()
        nt = txt
        if JS_TOP_MARKER in nt:
            nt = re.sub(
                rf"{re.escape(JS_TOP_MARKER)}(\.pnq-ov-panel\.[A-Za-z0-9_-]+\s*\{{\s*position:absolute;\s*top:)58px;(right:12px;\s*width:300px;\s*max-height:calc\(100%\s*-\s*)70px(\);)",
                r"\g<1>12px;\g<2>24px\g<3>",
                nt,
                count=1,
            )
        if nt != txt and not dry_run:
            _atomic_write_text(bpath, nt, mode=(os.stat(bpath).st_mode & 0o777) or 0o644)
        if nt != txt:
            n += 1
    patterns = [
        "/opt/unetlab/scripts/pnet_topomap.py",
        "/opt/unetlab/scripts/pnet_routeoverlay.py",
    ]
    for pat in patterns:
        for orig in sorted(glob.glob(_rp(root, pat) + ".orig")):
            dst = orig[:-5]
            if dry_run:
                log(f"Would restore {dst} from {orig}", "INFO")
            else:
                tmp_d = f"{dst}.tmp.{os.getpid()}"
                shutil.copy2(orig, tmp_d)
                os.replace(tmp_d, dst)
                _fix_perms(dst, 0o755 if dst.endswith(".py") else 0o644)
                os.remove(orig)
                log(f"Restored {dst}", "FIXED")
            n += 1
    for p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-topology-overlays-enhancements.js"))):
        if dry_run:
            log(f"Would remove {p}", "INFO")
        else:
            os.remove(p)
            log(f"Removed {p}", "FIXED")
        n += 1
    acl_dst = _rp(root, "/opt/unetlab/scripts/pnet_acldecode.py")
    if os.path.isfile(acl_dst):
        if dry_run:
            log(f"Would remove {acl_dst}", "INFO")
        else:
            os.remove(acl_dst)
            log(f"Removed {acl_dst}", "FIXED")
        n += 1
    log(f"Topology Overlays rollback complete ({n} item(s)).", "INFO")
    return True


def deploy_acldecode(root="/", dry_run=False, check_mode=False):
    """Deploy pure-stdlib pnet_acldecode.py (Wave 3 Device Tables & ACL matcher)."""
    if not os.path.isfile(ACL_DECODE):
        log(f"Missing helper: {ACL_DECODE}", "WARN")
        return False
    dst = _rp(root, "/opt/unetlab/scripts/pnet_acldecode.py")
    src_txt = open(ACL_DECODE, "r", encoding="utf-8").read()
    cur_txt = open(dst, "r", encoding="utf-8", errors="replace").read() if os.path.isfile(dst) else None
    if cur_txt == src_txt:
        log("pnet_acldecode.py synchronized.", "FIXED")
        return True
    if check_mode:
        log("pnet_acldecode.py out of date (--check failed).", "WARN")
        return False
    if dry_run:
        log(f"Would deploy {dst}.", "INFO")
        return True
    _atomic_write_text(dst, src_txt, mode=0o755, www_chown=False)
    log(f"Deployed {dst}.", "APPLIED")
    return True


def main():
    dry = "--dry-run" in sys.argv
    chk = "--check" in sys.argv
    rb = "--rollback" in sys.argv
    root = "/"
    if "--root" in sys.argv:
        idx = sys.argv.index("--root")
        if idx + 1 < len(sys.argv):
            root = sys.argv[idx + 1]

    if rb:
        sys.exit(0 if rollback(root=root, dry_run=dry) else 1)

    ok = True
    ok &= patch_lab_shell(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_css(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_frontend_enhancements(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_topomap(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_routeoverlay(root=root, dry_run=dry, check_mode=chk)
    ok &= deploy_acldecode(root=root, dry_run=dry, check_mode=chk)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
