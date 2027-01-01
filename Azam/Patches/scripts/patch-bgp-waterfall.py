#!/usr/bin/env python3
"""patch-bgp-waterfall.py — Universal BGP Best-Path Finder Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Dark & Light, Standalone or Clustered, Future .deb Releases):
  1. BW-BUG-01: Dual-stack IPv6 prefixes & IPv6 next-hops in pnet_bgpparse.py (Stage 1 & Stage 2)
  2. BW-BUG-02: Arista EOS LocPref alias, FRR/IOS-XE `best (...)` clauses, AS Confederation (65010 65020) parsing/len=0
  3. BW-BUG-03: Same-neighbor-AS MED guard, Cluster-List & Neighbor-IP tiebreakers, non-empty multi-path tiebreak label
  4. BW-BUG-04: Fix .bw-modal z-index (above top-right Undo/Notifications 100050) & Light-theme contrast tokens
  5. BW-BUG-05: Deploy pnetlab-bgp-waterfall-enhancements.js (prefix search/filters, viewport clamp, Esc, Export MD/JSON)
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-bgp-waterfall-enhancements.js")

CSS_MARKER = "/* AZAM-PATCH:BW-CSS */"
CSS_V2_MARKER = "/* AZAM-PATCH:BW-CSS-V2 */"
PY_MARKER = "# AZAM-PATCH:BW-PY"
PY_V2_MARKER = "# AZAM-PATCH:BW-PY-V2"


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


def patch_css(root="/", dry_run=False, check_mode=False):
    """Fix .bw-modal z-index overlap above #pnq-nh-pill / .pnq-undo-bar and add Light-theme contrast rules."""
    css_files = sorted(
        p for p in glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-bgp-waterfall.css"))
        if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak"))
    )
    if not css_files:
        return True

    all_ok = True
    for cpath in css_files:
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if CSS_MARKER in content and CSS_V2_MARKER in content:
            log(f"{cpath}: Already contains BW-CSS V2 fixes.", "FIXED")
            continue
        if check_mode:
            log(f"{cpath}: Missing BW-CSS V2 fixes (--check failed).", "WARN")
            all_ok = False
            continue
        if dry_run:
            log(f"{cpath}: Would apply BW-CSS V2 fixes.", "INFO")
            continue

        _backup(cpath)
        if CSS_MARKER in content:
            content = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", content)
        add_css = f"""
{CSS_MARKER}
{CSS_V2_MARKER}
.bw-toast {{ z-index: 100110 !important; }}
.bw-modal {{ z-index: 100095 !important; max-width: calc(100vw - 24px); max-height: calc(100vh - 76px); }}
body:not(.pnq-dark) .bw-modal, html.pnq-light .bw-modal, .pnq-theme-light .bw-modal {{
  background: var(--pnq-panel-bg, #ffffff); color: var(--pnq-panel-fg, #0f172a); border-color: var(--pnq-panel-border, #cbd5e1);
}}
body:not(.pnq-dark) .bw-src.ebgp, body:not(.pnq-dark) .bw-pill.in,
html.pnq-light .bw-src.ebgp, html.pnq-light .bw-pill.in,
.pnq-theme-light .bw-src.ebgp, .pnq-theme-light .bw-pill.in {{
  background: rgba(29, 78, 216, 0.12); color: #1e40af;
}}
body:not(.pnq-dark) .bw-src.ibgp, body:not(.pnq-dark) .bw-pill.out,
html.pnq-light .bw-src.ibgp, html.pnq-light .bw-pill.out,
.pnq-theme-light .bw-src.ibgp, .pnq-theme-light .bw-pill.out {{
  background: #e2e8f0; color: #334155;
}}
"""
        _atomic_write_text(cpath, content + add_css)
        log(f"{cpath}: Patched BW V2 z-index & Theme-var CSS.", "APPLIED")
    return all_ok


def patch_frontend_enhancements(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-bgp-waterfall-enhancements.js + dynamic SHA-8 cache-busters into themes/*/index.html."""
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
        dst_js = os.path.join(tdir, "js", "pnetlab-bgp-waterfall-enhancements.js")
        js_ok = os.path.isfile(dst_js) and open(dst_js, "r", encoding="utf-8", errors="replace").read() == src_js
        if not js_ok:
            if check_mode:
                log(f"{theme}: pnetlab-bgp-waterfall-enhancements.js out of date (--check failed).", "WARN")
                all_ok = False
            elif dry_run:
                log(f"{theme}: Would sync pnetlab-bgp-waterfall-enhancements.js.", "INFO")
            else:
                _atomic_write_text(dst_js, src_js)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{theme}/js/pnetlab-bgp-waterfall-enhancements.js synchronized.", "FIXED")

        idx = os.path.join(tdir, "index.html")
        if os.path.isfile(idx):
            with open(idx, "r", encoding="utf-8", errors="replace") as f:
                html = f.read()

            css_file = os.path.join(tdir, "css", "pnetlab-bgp-waterfall.css")
            css_ver = _file_ver(css_file) if os.path.isfile(css_file) else enh_ver

            new_html = re.sub(
                r'(pnetlab-bgp-waterfall\.css)(?:\?v=[^"\'\s<>]+)?',
                rf'\1?v={css_ver}',
                html,
            )
            tag = f'<script src="/themes/{theme}/js/pnetlab-bgp-waterfall-enhancements.js?v={enh_ver}"></script>'
            if "pnetlab-bgp-waterfall-enhancements.js" in new_html:
                new_html = re.sub(
                    r'<script[^>]+src=["\']/themes/[^"\']+/js/pnetlab-bgp-waterfall-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>',
                    tag,
                    new_html,
                )
            elif "</body>" in new_html:
                new_html = new_html.replace("</body>", f"  {tag}\n</body>", 1)

            if new_html != html:
                if check_mode:
                    log(f"themes/{theme}/index.html: BW enhancements tag or cache-buster drift (--check failed).", "WARN")
                    all_ok = False
                elif dry_run:
                    log(f"themes/{theme}/index.html: Would update BW enhancements tag & cache-busters.", "INFO")
                else:
                    _backup(idx)
                    _atomic_write_text(idx, new_html)
                    log(f"themes/{theme}/index.html: Registered BW enhancements script (?v={enh_ver}).", "APPLIED")
            else:
                log(f"themes/{theme}/index.html: BW enhancements script present.", "FIXED")
    return all_ok


def patch_bgpparse(root="/", dry_run=False, check_mode=False):
    """Upgrade pnet_bgpparse.py for IPv6, Arista EOS LocPref, FRR best(...), confederations, MED & tiebreakers."""
    bpath = _rp(root, "/opt/unetlab/scripts/pnet_bgpparse.py")
    if not os.path.isfile(bpath):
        return True
    with open(bpath, "r", encoding="utf-8", errors="replace") as f:
        src = f.read()
    if PY_MARKER in src:
        # Upgrade hosts patched with v1 MED guard (empty AS path) cleanly to v2.
        old_med = (
            '        if name == "MED":\n'
            '            nbrs = set(_first_nbr_as(p) for p in alive if _first_nbr_as(p) is not None)\n'
            '            if len(nbrs) > 1:'
        )
        new_med = (
            f'        # {PY_V2_MARKER}\n'
            '        if name == "MED":\n'
            '            nbrs = set(_first_nbr_as(p) for p in alive)\n'
            '            if len(nbrs) > 1:'
        )
        if PY_V2_MARKER in src:
            log("pnet_bgpparse.py already contains universal BW-PY V2 extensions.", "FIXED")
            return True
        if old_med in src:
            if check_mode:
                log("pnet_bgpparse.py missing BW-PY V2 MED guard (--check failed).", "WARN")
                return False
            if dry_run:
                log("Would upgrade pnet_bgpparse.py MED guard for empty AS-path.", "INFO")
                return True
            _atomic_write_text(bpath, src.replace(old_med, new_med, 1), mode=0o755, www_chown=False)
            log("Upgraded pnet_bgpparse.py MED guard (empty AS-path vs neighbor AS).", "APPLIED")
            return True
        log("pnet_bgpparse.py already contains universal BW-PY extensions.", "FIXED")
        return True
    if check_mode:
        log("pnet_bgpparse.py missing universal BW-PY extensions (--check failed).", "WARN")
        return False
    if dry_run:
        log("Would upgrade pnet_bgpparse.py (IPv6, EOS LocPref, FRR best(...), confeds, tiebreakers).", "INFO")
        return True

    new_src = src

    # 1. Columns helper: support Arista EOS "LocPref" alias alongside "LocPrf"
    old_cols = '''    for key, title in (("net", "Network"), ("nh", "Next Hop"),
                       ("metric", "Metric"), ("locprf", "LocPrf"),
                       ("weight", "Weight"), ("path", "Path")):
        cols[key] = header.find(title)'''
    new_cols = f'''    {PY_MARKER}
    for key, title in (("net", "Network"), ("nh", "Next Hop"),
                       ("metric", "Metric"), ("locprf", "LocPrf"),
                       ("weight", "Weight"), ("path", "Path")):
        cols[key] = header.find(title)
    if cols["locprf"] < 0:
        cols["locprf"] = header.find("LocPref")'''
    if old_cols not in new_src:
        log("Could not match _columns loop in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_cols, new_cols, 1)

    # 2. Tokenizer + confed-aware path length + Stage 1 dual-stack IPv4/IPv6 prefix peel
    old_parse_path = '''def _parse_path(path_str):
    """Split the Path field into (as_path, origin). The trailing token is the
    origin code (i/e/?); the rest are AS numbers, with AS_SET '{...}' and confed
    '(...)' segments preserved as strings. A locally originated route has an empty
    path (just the origin code)."""
    toks = path_str.split()
    if not toks:
        return [], None
    origin = ORIGIN_CODE.get(toks[-1])
    body = toks[:-1] if origin else toks
    as_path = []
    for t in body:
        as_path.append(int(t) if t.isdigit() else t)
    return as_path, origin'''

    new_parse_path = '''def _tokenize_as_segments(raw_str):
    """Split AS path keeping confed '(...)' and AS_SET '{...}' intact as single tokens."""
    return re.findall(r"\\([^)]+\\)|\\{[^}]+\\}|\\S+", (raw_str or "").strip())


def _aspath_len(as_path):
    """RFC 4271 / 5065 AS-path hop count: confederation '(...)' segments count as 0 hops."""
    n = 0
    for seg in (as_path or []):
        s = str(seg).strip()
        if s.startswith("(") and s.endswith(")"):
            continue
        n += 1
    return n


def _parse_path(path_str):
    """Split the Path field into (as_path, origin). The trailing token is the
    origin code (i/e/?); the rest are AS numbers, with AS_SET '{...}' and confed
    '(...)' segments preserved as strings. A locally originated route has an empty
    path (just the origin code)."""
    toks = _tokenize_as_segments(path_str)
    if not toks:
        return [], None
    origin = ORIGIN_CODE.get(toks[-1])
    body = toks[:-1] if origin else toks
    as_path = []
    for t in body:
        as_path.append(int(t) if t.isdigit() else t)
    return as_path, origin'''
    if old_parse_path not in new_src:
        log("Could not match _parse_path in pnet_bgpparse.py", "WARN")
        return False
    new_src = new_src.replace(old_parse_path, new_parse_path, 1)

    old_mnx = '''        mnx = re.match(
            r"^([sSdhxr*>=&|\\s]*?)([a-zA-Z]?)"
            r"(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?)(?=\\s|$)", ln)'''
    new_mnx = '''        mnx = re.match(
            r"^([sSdhxr*>=&|\\s]*?)([a-zA-Z]?)"
            r"(\\d{1,3}(?:\\.\\d{1,3}){3}(?:/\\d{1,2})?|(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?:/\\d{1,3})?)(?=\\s|$)", ln)'''
    if old_mnx not in new_src:
        log("Could not match IPv4 prefix peel regex in parse()", "WARN")
        return False
    new_src = new_src.replace(old_mnx, new_mnx, 1)

    # Detect upstream 8.4.7+ pnet_bgpparse.py (already ships as_path_known, confed-internal/external, FRR best(...), invalid_reason, reason codes)
    is_847_upstream = "_AS_PATH_TOKEN" in new_src and "as_path_known" in new_src

    if is_847_upstream:
        # 3a (8.4.7). Expand _NH_RE for dual-stack IPv6 next-hop/router-id while preserving annotation group(2)
        old_nh_847 = (
            '_NH_RE = re.compile(\n'
            '    r"^\\s+(\\d{1,3}(?:\\.\\d{1,3}){3})((?:\\s+\\([^)]*\\))*)"\n'
            '    r"\\s+from (\\S+) \\((\\d{1,3}(?:\\.\\d{1,3}){3})\\)")\n'
            '_AS_TOKEN = re.compile(r"^(?:\\d+|\\{[\\d, ]+\\}|\\([\\d ]+\\))$")\n'
            '_AS_PATH_TOKEN = re.compile(r"\\d+|\\{[\\d, ]+\\}|\\([\\d ]+\\)")'
        )
        new_nh_847 = (
            '_NH_RE = re.compile(\n'
            '    r"^\\s+(\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+(?:%[A-Za-z0-9_.:-]+)?)((?:\\s+\\([^)]*\\))*)"\n'
            '    r"\\s+from (\\S+) \\((\\d{1,3}(?:\\.\\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:]+)\\)")\n'
            '_AS_TOKEN = re.compile(r"^(?:\\d+|\\{[\\d,\\s]+\\}|\\([\\d\\s]+\\))$")\n'
            '_AS_PATH_TOKEN = re.compile(r"\\d+|\\{[\\d,\\s]+\\}|\\([\\d\\s]+\\)")'
        )
        if old_nh_847 not in new_src:
            log("Could not match 8.4.7 _NH_RE / _AS_PATH_TOKEN in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_nh_847, new_nh_847, 1)

        # 3b (8.4.7). Strip IPv6 link-local zone ID & add Cluster list / Originator parsing (preserving 8.4.7 fields)
        old_nh_line_847 = '                   "next_hop": nh.group(1),'
        new_nh_line_847 = '                   "next_hop": nh.group(1).split("%", 1)[0],'
        if old_nh_line_847 not in new_src:
            log("Could not match 8.4.7 next_hop assignment in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_nh_line_847, new_nh_line_847, 1)

        old_flags_847 = '                   "invalid_reason": invalid_reason, "flags": []}'
        new_flags_847 = '                   "cluster_len": 0, "originator_id": None,\n                   "invalid_reason": invalid_reason, "flags": []}'
        if old_flags_847 not in new_src:
            log("Could not match 8.4.7 invalid_reason dict tail in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_flags_847, new_flags_847, 1)

        old_orig_guard = '        if _ORIGIN_RE.match(ln) and cur is not None:'
        new_orig_guard = (
            '        if cur is not None:\n'
            '            mc = re.match(r"^\\s+Cluster list:\\s*(.+)$", ln, re.IGNORECASE)\n'
            '            if mc:\n'
            '                cur["cluster_len"] = len(mc.group(1).replace(",", " ").split())\n'
            '                continue\n'
            '            morig = re.match(r"^\\s+Originator:\\s*(\\S+)", ln, re.IGNORECASE)\n'
            '            if morig:\n'
            '                cur["originator_id"] = morig.group(1).rstrip(",")\n'
            '                continue\n'
            '        if _ORIGIN_RE.match(ln) and cur is not None:'
        )
        if old_orig_guard not in new_src:
            log("Could not match 8.4.7 _ORIGIN_RE branch in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_orig_guard, new_orig_guard, 1)

        old_saw_local = '''def _saw_local(nh_line, text):
    """A next-hop of 0.0.0.0 strongly implies a locally originated route; the
    Origin-line 'local'/'sourced' flag confirms it (set later)."""
    return nh_line.strip().startswith("0.0.0.0")'''
        new_saw_local = '''def _saw_local(nh_line, text):
    """A next-hop of 0.0.0.0 or :: strongly implies a locally originated route."""
    return bool(re.match(r"^(?:0\\.0\\.0\\.0|::)(?:\\s|$)", nh_line.strip()))'''
        if old_saw_local not in new_src:
            log("Could not match _saw_local in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_saw_local, new_saw_local, 1)

        old_end = '''    print("\\n%d failure(s)" % fails)'''
        extra_tests_847 = '''    # ---- BW-PY 8.4.7 tests: IPv6, EOS LocPref, FRR best(...), zone strip ----
    V6_TBL = (
        "     Network          Next Hop            Metric LocPref Weight Path\\n"
        " *>i2001:db8:1::/48   2001:db8:0:1::2          0    150      0 65010 i\\n"
        " * i                  2001:db8:0:2::2          0    100      0 65020 i\\n"
    )
    pv6 = parse(V6_TBL)
    check(len(pv6["prefixes"]) == 1 and pv6["prefixes"][0]["prefix"] == "2001:db8:1::/48",
          "BW-PY: IPv6 glued prefix + EOS LocPref parsed")
    check(pv6["prefixes"][0]["paths"][0]["local_pref"] == 150,
          "BW-PY: Arista EOS LocPref header recognized (150)")
    V6_DET = (
        "BGP routing table entry for 2001:db8:1::/48, version 9\\n"
        "Paths: (2 available, best #1, table default)\\n"
        "  65010\\n"
        "    2001:db8:0:1::2 (metric 15) from 2001:db8:0:1::2 (3.3.3.3)\\n"
        "      Origin IGP, metric 10, localpref 100, weight 0, valid, external, best (Older Path)\\n"
        "  (65001 65002) 65020\\n"
        "    fe80::2%eth0 from fe80::2 (3.3.3.3)\\n"
        "      Origin IGP, metric 5, localpref 100, weight 0, valid, external\\n"
    )
    dv6 = parse_detail(V6_DET)
    check(len(dv6["paths"]) == 2 and dv6["paths"][0]["best"],
          "BW-PY: IPv6 detail + FRR 'best (Older Path)' clause parsed")
    check(dv6["paths"][1]["next_hop"] == "fe80::2" and _aspath_len(dv6["paths"][1]["as_path"]) == 1,
          "BW-PY: IPv6 link-local zone stripped & confederation counts as 0 hops")
''' + old_end
        if old_end not in new_src:
            log("Could not match self-test trailer in pnet_bgpparse.py", "WARN")
            return False
        new_src = new_src.replace(old_end, extra_tests_847, 1)

        # In 8.4.7's PARSED_COUNT test, FE80::1 was used as an unparseable IPv6 line;
        # after dual-stack IPv6 support is enabled, replace that fixture line with a
        # genuinely non-IP token so the header-fallback guard test remains strict.
        new_src = new_src.replace(
            '"    FE80::1 (FE80::1) from FE80::1 (2001:db8::1)\\n"',
            '"    not-an-ip (invalid) from not-an-ip (not-a-rid)\\n"',
            1,
        )

        # Stamp V2 marker cleanly alongside BW-PY so re-runs are idempotent
        new_src = new_src.replace(f"    {PY_MARKER}\n", f"    {PY_MARKER}\n    # {PY_V2_MARKER}\n", 1)
        _backup(bpath)
        _atomic_write_text(bpath, new_src, mode=0o755, www_chown=False)
        log("Upgraded 8.4.7 pnet_bgpparse.py (IPv6, EOS LocPref, zone strip, Cluster list/Originator; preserving 8.4.7 ladder).", "APPLIED")
        return True

    log("pnet_bgpparse.py does not match PNETLab 8.4.7+ structure (_AS_PATH_TOKEN / as_path_known missing).", "WARN")
    return False

def rollback(root="/", dry_run=False):
    n = 0
    # Marker-scoped rollback for shared themes/*/index.html and pnetlab-bgp-waterfall.css
    for idx_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html"))):
        txt = open(idx_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(r'\n?[ \t]*<script[^>]+src=["\'][^"\']*pnetlab-bgp-waterfall-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>', "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(idx_p, nt, mode=0o644)
            log(f"Removed BW tag from {idx_p}", "FIXED")
            n += 1
    for css_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-bgp-waterfall.css"))):
        txt = open(css_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(css_p, nt, mode=0o644)
            log(f"Removed BW CSS block from {css_p}", "FIXED")
            n += 1
    for orig in sorted(glob.glob(_rp(root, "/opt/unetlab/scripts/pnet_bgpparse.py.orig"))):
        dst = orig[:-5]
        if dry_run:
            log(f"Would restore {dst} from {orig}", "INFO")
        else:
            tmp_d = f"{dst}.tmp.{os.getpid()}"
            shutil.copy2(orig, tmp_d)
            os.replace(tmp_d, dst)
            _fix_perms(dst, 0o755)
            os.remove(orig)
            log(f"Restored {dst}", "FIXED")
        n += 1
    for p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-bgp-waterfall-enhancements.js"))):
        if dry_run:
            log(f"Would remove {p}", "INFO")
        else:
            os.remove(p)
            log(f"Removed {p}", "FIXED")
        n += 1
    log(f"BGP Waterfall rollback complete ({n} item(s)).", "INFO")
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
    ok &= patch_css(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_frontend_enhancements(root=root, dry_run=dry, check_mode=chk)
    ok &= patch_bgpparse(root=root, dry_run=dry, check_mode=chk)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
