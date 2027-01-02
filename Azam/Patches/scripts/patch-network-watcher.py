#!/usr/bin/env python3
"""patch-network-watcher.py — Universal Network Watcher Fixes & Enhancements for Any PNetLab VM.
Maintained in Azam/Patches/scripts/ (supports --dry-run, --check, --rollback, --root <dir>).

Universal Fixes (Any Theme, Any Layout, Standalone or Clustered, Future .deb Upgrades):
  1. Quickbar & Sidebar Clearance + 2-Row Filter Grid + Button Contrast + Legacy CSS Cleanup
  2. Normalized ECMP interface matching (e0/0 <-> Ethernet0/0) inside lab-shell.*.js
  3. Companion UI Enhancements module (Quick Bundles, Live Active Flows with 1-WAY, inline decoded
     samples, alarms, VLAN/DSCP/DROP badges, 15s sparklines, PPS<->Kbps toggle, Inspect escalation,
     Per-filter Eye mute, JSON profiles, Idle Auto-Stop, pagehide sendBeacon teardown, Auto-boot sync,
     Dock<->Float snap, Inline row validation & placeholders)
  4. Backend pnetlab-linkwatchd.py smart decode fast-path + DSCP + bytes/Kbps + sysfs TAP drops + flood cap
"""

import glob
import hashlib
import os
import re
import shutil
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AZAM_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
ENH_OVERLAY = os.path.join(AZAM_DIR, "overlays", "pnetlab-network-watcher-enhancements.js")

JS_NORM_MARKER = "/* AZAM-PATCH:NW-NORM */"
CSS_MARKER = "/* AZAM-PATCH:NW-CSS */"
DAEMON_MARKER = "# AZAM-PATCH:NW-DAEMON"
RECORD_MARKER = "# AZAM-PATCH:NW-RECORD"
CACHE_VERSION = "azamnw1"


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
    """Normalize ECMP interface matching inside lab-shell.*.js without relying on single-letter names."""
    pattern = _rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js")
    bundles = sorted(p for p in glob.glob(pattern) if os.path.isfile(p) and not p.endswith((".orig", ".tmp", ".bak")))
    if not bundles:
        log("No lab-shell.*.js bundles found; skipping ECMP normalization.", "INFO")
        return True

    # Matches Stock minified Me(): const je=me._flipSide?me.dstLabel:me.srcLabel;return je!=null&&String(je).trim()===se
    norm_re = re.compile(
        r"const\s+(?P<je>[A-Za-z_$][\w$]*)\s*=\s*(?P<me>[A-Za-z_$][\w$]*)\._flipSide\?(?P=me)\.dstLabel:(?P=me)\.srcLabel;"
        r"\s*return\s+(?P=je)!=null&&String\((?P=je)\)\.trim\(\)===(?P<se>[A-Za-z_$][\w$]*)"
    )

    all_ok = True
    old_nrm_snip = (
        ".replace(/^fastethernet(?=\\d)/,'fa')"
        ".replace(/^(?:ethernet|eth)(?=\\d)/,'e')"
        ".replace(/\\.0$/,'');"
    )
    new_nrm_snip = (
        ".replace(/^gig(?:abitethernet)?(?=\\d)/,'gi')"
        ".replace(/^tengig(?:abitethernet)?(?=\\d)/,'te')"
        ".replace(/^hundredgig(?:e|abitethernet)?(?=\\d)/,'hu')"
        ".replace(/^fortygig(?:e|abitethernet)?(?=\\d)/,'fo')"
        ".replace(/^twentyfivegig(?:e|abitethernet)?(?=\\d)/,'twe')"
        ".replace(/^fast(?:ethernet)?(?=\\d)/,'fa')"
        ".replace(/^port-channel(?=\\d)/,'po')"
        ".replace(/^(?:ethernet|eth|et)(?=\\d)/,'e')"
        ".replace(/\\.0$/,'');"
    )
    for bpath in bundles:
        txt = open(bpath, "r", encoding="utf-8", errors="replace").read()
        if JS_NORM_MARKER in txt:
            if ".replace(/^hundredgig" in txt:
                log(f"{os.path.basename(bpath)}: Network Watcher ECMP normalization present.", "FIXED")
                continue
            if old_nrm_snip in txt:
                if check_mode or dry_run:
                    log(f"{os.path.basename(bpath)}: Needs extended _pnqNwNrm aliases ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                    if check_mode:
                        all_ok = False
                    continue
                upgraded = txt.replace(
                    ".replace(/^gigabitethernet(?=\\d)/,'gi').replace(/^tengigabitethernet(?=\\d)/,'te')" + old_nrm_snip,
                    new_nrm_snip,
                    1,
                )
                if upgraded != txt:
                    _atomic_write_text(bpath, upgraded, mode=(os.stat(bpath).st_mode & 0o777) or 0o644)
                    log(f"{os.path.basename(bpath)}: Extended _pnqNwNrm aliases.", "APPLIED")
                    continue
            log(f"{os.path.basename(bpath)}: Network Watcher ECMP normalization present.", "FIXED")
            continue

        m = norm_re.search(txt)
        if not m:
            log(f"{os.path.basename(bpath)}: ECMP Me() pattern not matched (upstream already changed or unsupported).", "WARN" if check_mode else "INFO")
            if check_mode:
                all_ok = False
            continue

        if check_mode or dry_run:
            log(f"{os.path.basename(bpath)}: Needs NW ECMP normalization ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue

        helper = (
            f"{JS_NORM_MARKER}"
            "const _pnqNwNrm=(v)=>String(v||'').trim().toLowerCase()"
            ".replace(/^gig(?:abitethernet)?(?=\\d)/,'gi')"
            ".replace(/^tengig(?:abitethernet)?(?=\\d)/,'te')"
            ".replace(/^hundredgig(?:e|abitethernet)?(?=\\d)/,'hu')"
            ".replace(/^fortygig(?:e|abitethernet)?(?=\\d)/,'fo')"
            ".replace(/^twentyfivegig(?:e|abitethernet)?(?=\\d)/,'twe')"
            ".replace(/^fast(?:ethernet)?(?=\\d)/,'fa')"
            ".replace(/^port-channel(?=\\d)/,'po')"
            ".replace(/^(?:ethernet|eth|et)(?=\\d)/,'e')"
            ".replace(/\\.0$/,'');"
            f"const {m.group('je')}={m.group('me')}._flipSide?{m.group('me')}.dstLabel:{m.group('me')}.srcLabel;"
            f"return {m.group('je')}!=null&&_pnqNwNrm({m.group('je')})===_pnqNwNrm({m.group('se')})"
        )
        new_txt = txt[:m.start()] + helper + txt[m.end():]
        _backup(bpath)
        st_mode = os.stat(bpath).st_mode & 0o777
        _atomic_write_text(bpath, new_txt, mode=st_mode or 0o644)
        log(f"{os.path.basename(bpath)}: Applied ECMP interface normalization.", "APPLIED")
    return all_ok


def patch_watcher_css(root="/", dry_run=False, check_mode=False):
    """Neutralize legacy fixed 680px/30px overrides in themes/*/css/pnetlab-network-watcher.css."""
    pattern = _rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-network-watcher.css")
    files = sorted(p for p in glob.glob(pattern) if os.path.isfile(p) and not p.endswith(".orig"))
    if not files:
        return True

    override_block = (
        f"\n{CSS_MARKER}\n"
        "/* Prevent legacy non-Svelte CSS bloat from overriding responsive 416px 2-row filter grid */\n"
        ".pnq-nw-panel { width: 416px; max-width: calc(100vw - 96px); }\n"
        ".pnq-nw-row input, .pnq-nw-row select { height: auto !important; padding: 3px 5px !important; font-size: 11px !important; }\n"
        ".pnq-nw-go { color: #ffffff !important; }\n"
    )
    all_ok = True
    for cpath in files:
        txt = open(cpath, "r", encoding="utf-8", errors="replace").read()
        if CSS_MARKER in txt:
            log(f"{os.path.basename(cpath)}: CSS normalization already present.", "FIXED")
            continue
        if check_mode or dry_run:
            log(f"{os.path.basename(cpath)}: Needs NW CSS override cleanup ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
            if check_mode:
                all_ok = False
            continue
        _backup(cpath)
        _atomic_write_text(cpath, txt.rstrip() + override_block, mode=0o644)
        log(f"{os.path.basename(cpath)}: Appended NW responsive CSS override cleanup.", "APPLIED")
    return all_ok


def deploy_enhancements_js_and_index(root="/", dry_run=False, check_mode=False):
    """Deploy pnetlab-network-watcher-enhancements.js and register cleanly in themes/*/index.html."""
    if not os.path.isfile(ENH_OVERLAY):
        log(f"Missing overlay JS: {ENH_OVERLAY}", "WARN")
        return False

    src_js = open(ENH_OVERLAY, "r", encoding="utf-8").read().replace("\r\n", "\n")
    theme_dirs = sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*")))
    all_ok = True

    for tdir in theme_dirs:
        if not os.path.isdir(tdir):
            continue
        idx_path = os.path.join(tdir, "index.html")
        if not os.path.isfile(idx_path):
            continue

        tname = os.path.basename(tdir)
        dst_js = os.path.join(tdir, "js", "pnetlab-network-watcher-enhancements.js")
        cur_js = open(dst_js, "r", encoding="utf-8", errors="replace").read().replace("\r\n", "\n") if os.path.isfile(dst_js) else ""
        if cur_js != src_js:
            if check_mode or dry_run:
                log(f"{dst_js}: Needs enhancements JS deployment ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                _atomic_write_text(dst_js, src_js, mode=0o644)
                log(f"Deployed {dst_js}.", "APPLIED")
        else:
            log(f"themes/{tname}/js/pnetlab-network-watcher-enhancements.js synchronized.", "FIXED")

        js_ver = _file_ver(dst_js) if os.path.isfile(dst_js) else CACHE_VERSION
        css_path = os.path.join(tdir, "css", "pnetlab-network-watcher.css")
        css_ver = _file_ver(css_path) if os.path.isfile(css_path) else CACHE_VERSION
        tag = f'<script defer src="/themes/{tname}/js/pnetlab-network-watcher-enhancements.js?v={js_ver}"></script>'
        idx_txt = open(idx_path, "r", encoding="utf-8", errors="replace").read()
        css_bump_re = re.compile(r'(/themes/[^/"\'\s>]+/css/pnetlab-network-watcher\.css)(?:\?[^"\'\s>]+)?')
        new_idx = css_bump_re.sub(rf"\1?v={css_ver}", idx_txt)
        for sh_path in sorted(glob.glob(os.path.join(tdir, "islands", "js", "lab-shell.*.js"))):
            if sh_path.endswith((".orig", ".tmp", ".bak")):
                continue
            sh_ver = _file_ver(sh_path)
            sh_pat = re.compile(rf'(src=["\']/themes/[^/"\'\s>]+/islands/js/{re.escape(os.path.basename(sh_path))})(?:\?[^"\'\s>]+)?')
            new_idx = sh_pat.sub(rf"\1?v={sh_ver}", new_idx)
        if "pnetlab-network-watcher-enhancements.js" not in new_idx:
            if "</body>" in new_idx:
                new_idx = new_idx.replace("</body>", f"  {tag}\n</body>", 1)
            else:
                new_idx = new_idx.rstrip() + f"\n{tag}\n"
        else:
            new_idx = re.sub(
                r'<script[^>]+pnetlab-network-watcher-enhancements\.js(?:\?[^"\']*)?[^>]*></script>',
                tag,
                new_idx,
            )

        if new_idx != idx_txt:
            if check_mode or dry_run:
                log(f"themes/{tname}/index.html: Needs Network Watcher enhancements script tag ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
                if check_mode:
                    all_ok = False
            else:
                _backup(idx_path)
                _atomic_write_text(idx_path, new_idx, mode=0o644)
                log(f"Registered NW enhancements script in themes/{tname}/index.html.", "APPLIED")
        else:
            log(f"themes/{tname}/index.html: Network Watcher enhancements script present.", "FIXED")
    return all_ok


def patch_linkwatch_daemon(root="/", dry_run=False, check_mode=False):
    """Upgrade pnetlab-linkwatchd.py with DSCP tag, wirelen kbps, interval decode fast-path, sysfs drops, capped alerts."""
    dpath = _rp(root, "/opt/unetlab/scripts/pnetlab-linkwatchd.py")
    if not os.path.isfile(dpath):
        log(f"{dpath} not present; skipping daemon patch.", "INFO")
        return True

    txt = open(dpath, "r", encoding="utf-8", errors="replace").read()
    if DAEMON_MARKER in txt:
        log("pnetlab-linkwatchd.py already contains Azam/Patches telemetry & decode fast-path.", "FIXED")
        return patch_linkwatch_record(dpath, txt, dry_run=dry_run, check_mode=check_mode)

    required_anchors = [
        'PROTO_NAMES = {',
        'if eth == 0x0800 and len(pkt) >= off + 20:  # IPv4',
        'if eth == 0x86DD and len(pkt) >= off + 40:  # IPv6',
        'sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        'sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        'self.reload_pending = False',
        '"last_sum_ts": 0.0}',
        'st["win"] += 1\n            st["last_ts"] = now\n            if now - st["last_sum_ts"] >= self.interval:\n                st["last_sum_ts"] = now\n                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n                                               vlan=aux_vlan(anc))\n                st["last"] = st["sample"]["summary"]\n                st["sample_ts"] = now',
        '"pps": round(st["win"] / dt, 1) if dt > 0 else 0,',
    ]
    missing = [a for a in required_anchors if a not in txt]
    if missing:
        log(f"pnetlab-linkwatchd.py anchor mismatch (skipping safely): {missing[0][:48]}", "WARN")
        return False

    if check_mode or dry_run:
        log(f"pnetlab-linkwatchd.py needs DSCP/kbps/fast-path/sysfs drops patch ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
        return not check_mode

    new_txt = txt
    # 1. Inject DSCP names & sysfs helper right before PROTO_NAMES
    dscp_block = (
        f"{DAEMON_MARKER}\n"
        "DSCP_NAMES = {\n"
        "    0: None, 8: 'CS1', 10: 'AF11', 12: 'AF12', 14: 'AF13', 16: 'CS2',\n"
        "    18: 'AF21', 20: 'AF22', 22: 'AF23', 24: 'CS3', 26: 'AF31',\n"
        "    28: 'AF32', 30: 'AF33', 32: 'CS4', 34: 'AF41', 36: 'AF42',\n"
        "    38: 'AF43', 40: 'CS5', 46: 'EF', 48: 'CS6', 56: 'CS7',\n"
        "}\n\n"
        "def _read_tap_drops(iface):\n"
        "    tot = 0\n"
        "    for metric in ('rx_dropped', 'tx_dropped'):\n"
        "        try:\n"
        "            with open('/sys/class/net/%s/statistics/%s' % (iface, metric), 'r') as f:\n"
        "                tot += int(f.read().strip() or 0)\n"
        "        except Exception:\n"
        "            pass\n"
        "    return tot\n\n"
        "PROTO_NAMES = {"
    )
    new_txt = new_txt.replace("PROTO_NAMES = {", dscp_block, 1)

    # 2. Decode DSCP on IPv4 & IPv6
    new_txt = new_txt.replace(
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        '            dscp = pkt[off + 1] >> 2\n'
        '            if dscp:\n'
        '                sample["dscp"] = DSCP_NAMES.get(dscp) or str(dscp)\n'
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=4, protocol=name)\n',
        1,
    )
    new_txt = new_txt.replace(
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        '            dscp6 = (((pkt[off] & 0x0F) << 4) | (pkt[off + 1] >> 4)) >> 2\n'
        '            if dscp6:\n'
        '                sample["dscp"] = DSCP_NAMES.get(dscp6) or str(dscp6)\n'
        '            sample.update(src_ip=src, dst_ip=dst, ip_version=6, protocol=name)\n',
        1,
    )

    # 3. Byte counters + drop/capped tracking in Watcher._key, drain, write_snapshot
    new_txt = new_txt.replace(
        'self.reload_pending = False',
        'self.reload_pending = False\n        self.prev_drops = {}\n        self.capped_taps = set()',
        1,
    )
    new_txt = new_txt.replace(
        '"last_sum_ts": 0.0}',
        '"last_sum_ts": 0.0, "win_bytes": 0, "total_bytes": 0}',
        1,
    )
    old_drain = (
        '    def drain(self, sock, iface, fid):\n'
        '        now = time.time()\n'
        '        for _ in range(MAX_READS_PER_TICK):\n'
        '            try:\n'
        '                # MSG_TRUNC returns the frame\'s real length, not the bytes copied.\n'
        '                wirelen, anc, _, addr = sock.recvmsg_into([self.buf], ANC_BUFSIZE,\n'
        '                                                          socket.MSG_TRUNC)\n'
        '            except BlockingIOError:\n'
        '                return True\n'
        '            except OSError as e:\n'
        '                # Only a genuinely removed tap ends the watch. ENETDOWN here is a\n'
        '                # one-shot pending error (the tap was admin-down at bind time, or a\n'
        '                # link flap) that recvfrom delivers once and clears — consume it and\n'
        '                # keep watching, else a single blip kills the whole watch and the UI\n'
        '                # shows "Watch ended (engine side)".\n'
        '                if e.errno in (errno.ENODEV, errno.ENXIO):\n'
        '                    return False                   # tap gone\n'
        '                return True\n'
        '            # inverted on host taps: PACKET_OUTGOING = bridge -> guest ("in")\n'
        '            direction = "in" if addr[2] == PACKET_OUTGOING else "out"\n'
        '            st = self._key(iface, fid, direction)\n'
        '            st["total"] += 1\n'
        '            st["win"] += 1\n'
        '            st["last_ts"] = now\n'
        '            if now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now\n'
        '        return True'
    )
    new_drain = (
        '    def drain(self, sock, iface, fid):\n'
        '        now = time.time()\n'
        '        reads = 0\n'
        '        for reads in range(1, MAX_READS_PER_TICK + 1):\n'
        '            try:\n'
        '                wirelen, anc, _, addr = sock.recvmsg_into([self.buf], ANC_BUFSIZE,\n'
        '                                                          socket.MSG_TRUNC)\n'
        '            except BlockingIOError:\n'
        '                return True\n'
        '            except OSError as e:\n'
        '                if e.errno in (errno.ENODEV, errno.ENXIO):\n'
        '                    return False\n'
        '                return True\n'
        '            direction = "in" if addr[2] == PACKET_OUTGOING else "out"\n'
        '            st = self._key(iface, fid, direction)\n'
        '            st["total"] += 1\n'
        '            st["win"] += 1\n'
        '            st["win_bytes"] += wirelen\n'
        '            st["total_bytes"] += wirelen\n'
        '            st["last_ts"] = now\n'
        '            if now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now\n'
        '        if reads >= MAX_READS_PER_TICK:\n'
        '            self.capped_taps.add(iface)\n'
        '        return True'
    )
    if old_drain not in new_txt:
        log("pnetlab-linkwatchd.py drain() block not matched; skipping cleanly.", "WARN")
        return False
    new_txt = new_txt.replace(old_drain, new_drain, 1)

    old_snap = (
        '            ent[direction] = {\n'
        '                "pps": round(st["win"] / dt, 1) if dt > 0 else 0,\n'
        '                "total": st["total"],\n'
        '                "last_ts": round(st["last_ts"], 1),\n'
        '                "last": st["last"],\n'
        '                "sample": st["sample"],\n'
        '                "sample_ts": round(st["sample_ts"], 3),\n'
        '            }\n'
        '            st["win"] = 0\n'
        '        snap = {"ts": round(time.time(), 1), "watch_id": self.watch_id,\n'
        '                "filters": [f["id"] for f in self.filters], "taps": taps}'
    )
    new_snap = (
        '            ent[direction] = {\n'
        '                "pps": round(st["win"] / dt, 1) if dt > 0 else 0,\n'
        '                "kbps": round((st["win_bytes"] * 8.0 / 1000.0) / dt, 1) if dt > 0 else 0,\n'
        '                "bytes": st["total_bytes"],\n'
        '                "total": st["total"],\n'
        '                "last_ts": round(st["last_ts"], 1),\n'
        '                "last": st["last"],\n'
        '                "sample": st["sample"],\n'
        '                "sample_ts": round(st["sample_ts"], 3),\n'
        '            }\n'
        '            st["win"] = 0\n'
        '            st["win_bytes"] = 0\n'
        '        drops = {}\n'
        '        for iface in self.interfaces:\n'
        '            cur_d = _read_tap_drops(iface)\n'
        '            prev_d = self.prev_drops.get(iface)\n'
        '            self.prev_drops[iface] = cur_d\n'
        '            if prev_d is not None and cur_d > prev_d:\n'
        '                drops[iface] = cur_d - prev_d\n'
        '        snap = {"ts": round(time.time(), 1), "watch_id": self.watch_id,\n'
        '                "filters": [f["id"] for f in self.filters], "taps": taps}\n'
        '        if drops:\n'
        '            snap["drops"] = drops\n'
        '        if self.capped_taps:\n'
        '            snap["capped"] = {t: True for t in self.capped_taps}\n'
        '            self.capped_taps.clear()'
    )
    if old_snap not in new_txt:
        log("pnetlab-linkwatchd.py write_snapshot() block not matched; skipping cleanly.", "WARN")
        return False
    new_txt = new_txt.replace(old_snap, new_snap, 1)

    _backup(dpath)
    st_mode = os.stat(dpath).st_mode & 0o777
    _atomic_write_text(dpath, new_txt, mode=st_mode or 0o755, www_chown=False)
    log("Patched pnetlab-linkwatchd.py (DSCP + kbps + decode fast-path + sysfs drops + capped alerts).", "APPLIED")
    return patch_linkwatch_record(dpath, new_txt, dry_run=dry_run, check_mode=check_mode)


def patch_linkwatch_record(dpath, txt, dry_run=False, check_mode=False):
    """Wave 1 upgrade: SO_TIMESTAMPNS=35 kernel timestamps, correlation fields & gated Record event ring."""
    if RECORD_MARKER in txt:
        log("pnetlab-linkwatchd.py already contains Azam/Patches Wave 1 Record ring & SO_TIMESTAMPNS.", "FIXED")
        return True

    required = [
        "import ctypes\n",
        "ANC_BUFSIZE = 64",
        "s.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)\n",
        "def aux_vlan(ancdata):",
        "self.capped_taps = set()",
        'st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,',
        "def cleanup(self):",
        "while not self.stopping:\n            if self.reload_pending:",
        "if now - last_tick >= self.interval:\n                self.write_snapshot(now - last_tick)",
    ]
    missing = [a for a in required if a not in txt]
    if missing:
        log(f"pnetlab-linkwatchd.py Wave 1 anchor mismatch (skipping safely): {missing[0][:52]}", "WARN")
        return False

    if check_mode or dry_run:
        log(f"pnetlab-linkwatchd.py needs Wave 1 SO_TIMESTAMPNS & Record ring ({'Check' if check_mode else 'Dry Run'}).", "WARN" if check_mode else "APPLIED")
        return not check_mode

    new_txt = txt
    # 1. Imports + constants + kernel timestamp/correlation helpers
    new_txt = new_txt.replace(
        "import ctypes\n",
        "import collections\nimport ctypes\nimport hashlib\n",
        1,
    )
    new_txt = new_txt.replace(
        "ANC_BUFSIZE = 64",
        "ANC_BUFSIZE = 128\nSO_TIMESTAMPNS = 35  # Linux x86_64 SOL_SOCKET SO_TIMESTAMPNS\nTS_NS_STRUCT = struct.Struct('=qq')",
        1,
    )
    new_txt = new_txt.replace(
        "    s.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)\n",
        "    s.setsockopt(SOL_PACKET, PACKET_AUXDATA, 1)\n"
        "    try:\n"
        "        s.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)\n"
        "    except OSError:\n"
        "        pass\n",
        1,
    )

    rec_helpers = (
        f"{RECORD_MARKER}\n"
        "def aux_meta(ancdata):\n"
        "    \"\"\"Return (vlan_or_None, ts_ns_or_None) from PACKET_AUXDATA + SO_TIMESTAMPNS.\"\"\"\n"
        "    vid = None\n"
        "    ts_ns = None\n"
        "    for level, kind, data in ancdata:\n"
        "        if level == SOL_PACKET and kind == PACKET_AUXDATA and len(data) >= AUXDATA.size:\n"
        "            status, _, _, _, _, tci, _ = AUXDATA.unpack_from(data)\n"
        "            if status & TP_STATUS_VLAN_VALID:\n"
        "                vid = tci & 0x0FFF\n"
        "        elif level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS and len(data) >= TS_NS_STRUCT.size:\n"
        "            sec, nsec = TS_NS_STRUCT.unpack_from(data)\n"
        "            ts_ns = sec * 1_000_000_000 + nsec\n"
        "    return vid, ts_ns\n\n\n"
        "def _payload_hash8(pkt, po):\n"
        "    if po >= len(pkt):\n"
        "        return None\n"
        "    chunk = pkt[po:po + 64]\n"
        "    return hashlib.sha1(chunk).hexdigest()[:8] if chunk else None\n\n\n"
        "def extract_corr_fields(pkt, wirelen, vlan=None):\n"
        "    \"\"\"Extract correlation & header-diff fields (called ONLY while Record is active).\"\"\"\n"
        "    f = {'wirelen': wirelen}\n"
        "    n = len(pkt)\n"
        "    if n < 14:\n"
        "        return f\n"
        "    if pkt[:5] == b'\\x01\\x00\\x0c\\x00\\x00' and pkt[14:17] == b'\\xaa\\xaa\\x03' and n >= 40:\n"
        "        vlan = struct.unpack_from('!H', pkt, 20)[0] >> 1\n"
        "        pkt = pkt[26:]\n"
        "        n = len(pkt)\n"
        "    f['dst_mac'] = _mac(pkt[:6])\n"
        "    f['src_mac'] = _mac(pkt[6:12])\n"
        "    eth = struct.unpack_from('!H', pkt, 12)[0]\n"
        "    off = 14\n"
        "    vids = [] if vlan is None else [vlan]\n"
        "    while eth in (0x8100, 0x88A8, 0x9100) and n >= off + 4 and len(vids) < 2:\n"
        "        vids.append(struct.unpack_from('!H', pkt, off)[0] & 0x0FFF)\n"
        "        eth = struct.unpack_from('!H', pkt, off + 2)[0]\n"
        "        off += 4\n"
        "    f['eth_type'] = '0x%04x' % eth\n"
        "    if vids:\n"
        "        f['outer_vlan'] = vids[0]\n"
        "        if len(vids) > 1:\n"
        "            f['inner_vlan'] = vids[1]\n"
        "    if eth in (0x8847, 0x8848) and n >= off + 4:\n"
        "        mhdr = struct.unpack_from('!I', pkt, off)[0]\n"
        "        f['mpls_label'] = mhdr >> 12\n"
        "        f['mpls_ttl'] = mhdr & 0xFF\n"
        "    elif eth == 0x0806 and n >= off + 28:\n"
        "        htype, ptype, hlen, plen, op = struct.unpack_from('!HHBBH', pkt, off)\n"
        "        if htype == 1 and ptype == 0x0800 and hlen == 6 and plen == 4:\n"
        "            f['arp_op'] = op\n"
        "            f['arp_sha'] = _mac(pkt[off + 8:off + 14])\n"
        "            f['arp_spa'] = socket.inet_ntop(socket.AF_INET, pkt[off + 14:off + 18])\n"
        "            f['arp_tha'] = _mac(pkt[off + 18:off + 24])\n"
        "            f['arp_tpa'] = socket.inet_ntop(socket.AF_INET, pkt[off + 24:off + 28])\n"
        "            f['payload_sha1_8'] = _payload_hash8(pkt, off)\n"
        "    elif eth == 0x0800 and n >= off + 20:\n"
        "        ihl = (pkt[off] & 0x0F) * 4\n"
        "        if pkt[off] >> 4 == 4 and ihl >= 20 and n >= off + ihl:\n"
        "            tos = pkt[off + 1]\n"
        "            flags_frag = struct.unpack_from('!H', pkt, off + 6)[0]\n"
        "            proto = pkt[off + 9]\n"
        "            f.update(\n"
        "                ip_version=4,\n"
        "                ip_id=struct.unpack_from('!H', pkt, off + 4)[0],\n"
        "                df=bool(flags_frag & 0x4000),\n"
        "                frag_off=flags_frag & 0x1FFF,\n"
        "                ttl=pkt[off + 8],\n"
        "                ip_proto=proto,\n"
        "                dscp=DSCP_NAMES.get(tos >> 2) or (str(tos >> 2) if (tos >> 2) else None),\n"
        "                ecn=tos & 0x03,\n"
        "                ip_cksum='0x%04x' % struct.unpack_from('!H', pkt, off + 10)[0],\n"
        "                src_ip=socket.inet_ntop(socket.AF_INET, pkt[off + 12:off + 16]),\n"
        "                dst_ip=socket.inet_ntop(socket.AF_INET, pkt[off + 16:off + 20]),\n"
        "            )\n"
        "            if not (flags_frag & 0x1FFF):\n"
        "                _extract_l4_fields(f, proto, pkt, off + ihl)\n"
        "    elif eth == 0x86DD and n >= off + 40 and pkt[off] >> 4 == 6:\n"
        "        tc = ((pkt[off] & 0x0F) << 4) | (pkt[off + 1] >> 4)\n"
        "        proto = pkt[off + 6]\n"
        "        l4off = off + 40\n"
        "        frag = False\n"
        "        for _ in range(8):\n"
        "            if proto in (0, 43, 60) and n >= l4off + 2:\n"
        "                proto, sz = pkt[l4off], (pkt[l4off + 1] + 1) * 8\n"
        "            elif proto == 44 and n >= l4off + 8:\n"
        "                if struct.unpack_from('!H', pkt, l4off + 2)[0] & 0xFFF8:\n"
        "                    frag = True\n"
        "                    break\n"
        "                proto, sz = pkt[l4off], 8\n"
        "            elif proto == 51 and n >= l4off + 2:\n"
        "                proto, sz = pkt[l4off], (pkt[l4off + 1] + 2) * 4\n"
        "            else:\n"
        "                break\n"
        "            if n < l4off + sz:\n"
        "                break\n"
        "            l4off += sz\n"
        "        f.update(\n"
        "            ip_version=6,\n"
        "            ttl=pkt[off + 7],\n"
        "            ip_proto=proto,\n"
        "            dscp=DSCP_NAMES.get(tc >> 2) or (str(tc >> 2) if (tc >> 2) else None),\n"
        "            ecn=tc & 0x03,\n"
        "            src_ip=socket.inet_ntop(socket.AF_INET6, pkt[off + 8:off + 24]),\n"
        "            dst_ip=socket.inet_ntop(socket.AF_INET6, pkt[off + 24:off + 40]),\n"
        "        )\n"
        "        if not frag:\n"
        "            _extract_l4_fields(f, proto, pkt, l4off)\n"
        "    return f\n\n\n"
        "def _extract_l4_fields(f, proto, pkt, lo):\n"
        "    n = len(pkt)\n"
        "    if proto == 6 and n >= lo + 20:\n"
        "        sp, dp, seq, ack = struct.unpack_from('!HHII', pkt, lo)\n"
        "        doff = (pkt[lo + 12] >> 4) * 4\n"
        "        fl = pkt[lo + 13]\n"
        "        f.update(sport=sp, dport=dp, tcp_seq=seq, tcp_ack=ack,\n"
        "                 tcp_flags='0x%02x' % fl, tcp_win=struct.unpack_from('!H', pkt, lo + 14)[0],\n"
        "                 payload_sha1_8=_payload_hash8(pkt, lo + max(20, doff)))\n"
        "    elif proto == 17 and n >= lo + 8:\n"
        "        sp, dp = struct.unpack_from('!HH', pkt, lo)\n"
        "        f.update(sport=sp, dport=dp, payload_sha1_8=_payload_hash8(pkt, lo + 8))\n"
        "        if (dp in (4789, 8472) or sp in (4789, 8472)) and n >= lo + 16 and (pkt[lo + 8] & 0x08):\n"
        "            f['vni'] = struct.unpack_from('!I', pkt, lo + 12)[0] >> 8\n"
        "    elif proto in (1, 58) and n >= lo + 4:\n"
        "        itype, icode = pkt[lo], pkt[lo + 1]\n"
        "        f.update(icmp_type=itype, icmp_code=icode)\n"
        "        if ((proto == 1 and itype in (0, 8, 13, 14)) or (proto == 58 and itype in (128, 129))) and n >= lo + 8:\n"
        "            iid, iseq = struct.unpack_from('!HH', pkt, lo + 4)\n"
        "            f.update(icmp_id=iid, icmp_seq=iseq, payload_sha1_8=_payload_hash8(pkt, lo + 8))\n"
        "        else:\n"
        "            f['payload_sha1_8'] = _payload_hash8(pkt, lo + 4)\n"
        "    elif proto == 50 and n >= lo + 8:\n"
        "        spi, eseq = struct.unpack_from('!II', pkt, lo)\n"
        "        f.update(esp_spi='0x%08x' % spi, esp_seq=eseq, encrypted=True)\n"
        "    else:\n"
        "        f['payload_sha1_8'] = _payload_hash8(pkt, lo)\n\n\n"
        "def aux_vlan(ancdata):"
    )
    new_txt = new_txt.replace("def aux_vlan(ancdata):", rec_helpers, 1)

    # 2. Watcher init fields
    new_txt = new_txt.replace(
        "self.capped_taps = set()",
        "self.capped_taps = set()\n"
        "        self.record_path = os.path.join(LW_DIR, watch_id + '.record')\n"
        "        self.events_path = os.path.join(LW_DIR, watch_id + '.events.json')\n"
        "        self.links_path = os.path.join(LW_DIR, watch_id + '.links.json')\n"
        "        self.rec_active = False\n"
        "        self.rec_id = ''\n"
        "        self.rec_events = None\n"
        "        self.rec_seq = 0\n"
        "        self.rec_dropped = 0\n"
        "        self.rec_started_at = 0.0\n"
        "        self.rec_max_events = 5000\n"
        "        self.rec_max_sec = 60.0\n"
        "        self.rec_links = {}\n"
        "        self.rec_clock = {}\n"
        "        self.rec_truncated = False\n"
        "        self.rec_dirty = False\n"
        "        self.rec_seen = collections.deque(maxlen=256)",
        1,
    )

    # 3. Record methods right before drain()
    rec_methods = (
        "    def _load_rec_links(self):\n"
        "        mapping = {}\n"
        "        try:\n"
        "            with open(self.links_path) as f:\n"
        "                raw = json.load(f)\n"
        "            items = raw if isinstance(raw, list) else raw.get('links', []) if isinstance(raw, dict) else []\n"
        "            for lk in items:\n"
        "                if not isinstance(lk, dict) or not lk.get('tap'):\n"
        "                    continue\n"
        "                src = lk.get('src') or {}\n"
        "                dst = lk.get('dst') or {}\n"
        "                mapping[lk['tap']] = {\n"
        "                    'src_name': src.get('name') or lk['tap'],\n"
        "                    'src_iface': src.get('iface') or '',\n"
        "                    'src_node_id': src.get('node_id'),\n"
        "                    'dst_name': dst.get('name') or '',\n"
        "                    'dst_iface': dst.get('iface') or '',\n"
        "                    'dst_node_id': dst.get('node_id'),\n"
        "                    'network_id': lk.get('network_id'),\n"
        "                    'flip': bool(lk.get('flip', False)),\n"
        "                }\n"
        "        except Exception:\n"
        "            pass\n"
        "        return mapping\n\n"
        "    def _sync_record_state(self, now):\n"
        "        if os.path.isfile(self.record_path):\n"
        "            try:\n"
        "                with open(self.record_path) as f:\n"
        "                    rc = json.load(f)\n"
        "            except Exception:\n"
        "                rc = {}\n"
        "            rid = str(rc.get('rec_id') or rc.get('started_at') or '1')\n"
        "            if (not self.rec_active) or (rid != self.rec_id):\n"
        "                self.rec_id = rid\n"
        "                self.rec_max_events = max(10, min(5000, int(rc.get('max_events', 5000) or 5000)))\n"
        "                self.rec_max_sec = max(1.0, min(60.0, float(rc.get('max_sec', 60) or 60)))\n"
        "                self.rec_started_at = now\n"
        "                self.rec_seq = 0\n"
        "                self.rec_dropped = 0\n"
        "                self.rec_truncated = False\n"
        "                self.rec_events = collections.deque(maxlen=self.rec_max_events)\n"
        "                self.rec_seen.clear()\n"
        "                self.rec_links = self._load_rec_links()\n"
        "                self.rec_clock = {\n"
        "                    'clock_offset_ms': rc.get('clock_offset_ms'),\n"
        "                    'clock_rms_ms': rc.get('clock_rms_ms'),\n"
        "                }\n"
        "                self.rec_active = True\n"
        "                self.rec_dirty = True\n"
        "                self.write_events(active=True)\n"
        "            elif now - self.rec_started_at >= self.rec_max_sec:\n"
        "                self.rec_truncated = True\n"
        "                self.rec_active = False\n"
        "                try:\n"
        "                    os.unlink(self.record_path)\n"
        "                except OSError:\n"
        "                    pass\n"
        "                self.write_events(active=False)\n"
        "        elif self.rec_active:\n"
        "            self.rec_active = False\n"
        "            self.write_events(active=False)\n\n"
        "    def _record_packet(self, raw_pkt, wirelen, vlan, ts_ns, iface, fid, direction):\n"
        "        if self.rec_events is None:\n"
        "            return\n"
        "        fields = extract_corr_fields(raw_pkt, wirelen, vlan=vlan)\n"
        "        dkey = (iface, ts_ns, wirelen, direction, fields.get('src_mac'), fields.get('dst_mac'))\n"
        "        if dkey in self.rec_seen:\n"
        "            return\n"
        "        self.rec_seen.append(dkey)\n"
        "        sample = describe_packet(raw_pkt, wirelen, vlan=vlan)\n"
        "        lk = self.rec_links.get(iface) or {}\n"
        "        s_nm = lk.get('src_name') or iface\n"
        "        d_nm = lk.get('dst_name') or 'Net'\n"
        "        eff_out = (direction == 'out') ^ bool(lk.get('flip', False))\n"
        "        last_dev, at_dev = (s_nm, d_nm) if eff_out else (d_nm, s_nm)\n"
        "        if len(self.rec_events) == self.rec_events.maxlen:\n"
        "            self.rec_dropped += 1\n"
        "            self.rec_truncated = True\n"
        "        self.rec_events.append({\n"
        "            'seq': self.rec_seq,\n"
        "            'ts_ns': ts_ns,\n"
        "            'tap': iface,\n"
        "            'fid': fid,\n"
        "            'dir': direction,\n"
        "            'network_id': lk.get('network_id'),\n"
        "            'last_device': last_dev,\n"
        "            'at_device': at_dev,\n"
        "            'src_iface': lk.get('src_iface') or '',\n"
        "            'dst_iface': lk.get('dst_iface') or '',\n"
        "            'proto': sample.get('protocol') or 'Ethernet',\n"
        "            'kind': sample.get('kind') or '',\n"
        "            'info': sample.get('summary') or ('%dB' % wirelen),\n"
        "            'vlan': sample.get('vlan') or '',\n"
        "            'src_ip': sample.get('src_ip') or '',\n"
        "            'dst_ip': sample.get('dst_ip') or '',\n"
        "            'fields': fields,\n"
        "        })\n"
        "        self.rec_seq += 1\n"
        "        self.rec_dirty = True\n\n"
        "    def write_events(self, active):\n"
        "        if self.rec_events is None:\n"
        "            return\n"
        "        payload = {\n"
        "            'watch_id': self.watch_id,\n"
        "            'rec_id': self.rec_id,\n"
        "            'active': bool(active),\n"
        "            'started_at': round(self.rec_started_at, 3),\n"
        "            'updated_at': round(time.time(), 3),\n"
        "            'event_count': len(self.rec_events),\n"
        "            'next_seq': self.rec_seq,\n"
        "            'dropped': self.rec_dropped,\n"
        "            'truncated': self.rec_truncated,\n"
        "            'max_events': self.rec_max_events,\n"
        "            'max_sec': self.rec_max_sec,\n"
        "            'clock_offset_ms': self.rec_clock.get('clock_offset_ms'),\n"
        "            'clock_rms_ms': self.rec_clock.get('clock_rms_ms'),\n"
        "            'events': list(self.rec_events),\n"
        "        }\n"
        "        tmp = self.events_path + '.tmp'\n"
        "        with open(tmp, 'w') as f:\n"
        "            json.dump(payload, f, separators=(',', ':'))\n"
        "        os.chmod(tmp, 0o644)\n"
        "        os.replace(tmp, self.events_path)\n"
        "        self.rec_dirty = False\n\n"
        "    def drain(self, sock, iface, fid):"
    )
    new_txt = new_txt.replace("    def drain(self, sock, iface, fid):", rec_methods, 1)

    # 4. Call aux_meta + _record_packet in drain()
    old_sample = (
        '            if now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now'
    )
    new_sample = (
        '            if self.rec_active:\n'
        '                _vid, _ts_ns = aux_meta(anc)\n'
        '                _raw_pkt = bytes(self.buf[:min(wirelen, SNAPLEN)])\n'
        '                if _ts_ns is None:\n'
        '                    _ts_ns = int(time.time() * 1_000_000_000)\n'
        '                self._record_packet(_raw_pkt, wirelen, _vid, _ts_ns, iface, fid, direction)\n'
        '                if now - st["last_sum_ts"] >= self.interval:\n'
        '                    st["last_sum_ts"] = now\n'
        '                    st["sample"] = describe_packet(_raw_pkt, wirelen, vlan=_vid)\n'
        '                    st["last"] = st["sample"]["summary"]\n'
        '                    st["sample_ts"] = now\n'
        '            elif now - st["last_sum_ts"] >= self.interval:\n'
        '                st["last_sum_ts"] = now\n'
        '                st["sample"] = describe_packet(bytes(self.buf[:min(wirelen, SNAPLEN)]), wirelen,\n'
        '                                               vlan=aux_vlan(anc))\n'
        '                st["last"] = st["sample"]["summary"]\n'
        '                st["sample_ts"] = now'
    )
    if old_sample not in new_txt:
        log("pnetlab-linkwatchd.py Wave 1 sample block not matched; skipping safely.", "WARN")
        return False
    new_txt = new_txt.replace(old_sample, new_sample, 1)

    # 5. Sync record state in run loop & flush events on tick / stop
    new_txt = new_txt.replace(
        "while not self.stopping:\n            if self.reload_pending:",
        "while not self.stopping:\n            self._sync_record_state(time.time())\n            if self.reload_pending:",
        1,
    )
    new_txt = new_txt.replace(
        "if now - last_tick >= self.interval:\n                self.write_snapshot(now - last_tick)",
        "if now - last_tick >= self.interval:\n                self.write_snapshot(now - last_tick)\n                if self.rec_active and self.rec_dirty:\n                    self.write_events(active=True)",
        1,
    )
    new_txt = new_txt.replace(
        "for p in (self.snap_path, self.conf_path, self.hb_path, links_sidecar):",
        "for p in (self.snap_path, self.conf_path, self.hb_path, links_sidecar, self.record_path, self.events_path):",
        1,
    )
    # Flush final active=False if exiting via SIGTERM while recording
    new_txt = new_txt.replace(
        "if self.stopping:\n            return",
        "if self.rec_active:\n            self.rec_active = False\n            try:\n                os.unlink(self.record_path)\n            except OSError:\n                pass\n            try:\n                self.write_events(active=False)\n            except Exception:\n                pass\n        if self.stopping:\n            return",
        1,
    )

    _backup(dpath)
    st_mode = os.stat(dpath).st_mode & 0o777
    _atomic_write_text(dpath, new_txt, mode=st_mode or 0o755, www_chown=False)
    log("Patched pnetlab-linkwatchd.py (Wave 1 SO_TIMESTAMPNS=35 + corr fields + gated Record ring).", "APPLIED")
    return True


def rollback(root="/", dry_run=False):
    restored = 0
    # Marker-scoped rollback on shared lab-shell.*.js, index.html, and pnetlab-network-watcher.css
    for idx_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/index.html"))):
        txt = open(idx_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(r'\n?[ \t]*<script[^>]+src=["\'][^"\']*pnetlab-network-watcher-enhancements\.js(?:\?[^"\']*)?["\'][^>]*></script>', "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(idx_p, nt, mode=0o644)
        if nt != txt:
            restored += 1
    for css_p in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/css/pnetlab-network-watcher.css"))):
        txt = open(css_p, "r", encoding="utf-8", errors="replace").read()
        nt = re.sub(rf"\n?{re.escape(CSS_MARKER)}[\s\S]*?(?=\n/\* AZAM-PATCH:|\Z)", "", txt)
        if nt != txt and not dry_run:
            _atomic_write_text(css_p, nt, mode=0o644)
        if nt != txt:
            restored += 1
    for bpath in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/islands/js/lab-shell.*.js"))):
        if bpath.endswith((".orig", ".tmp", ".bak")):
            continue
        txt = open(bpath, "r", encoding="utf-8", errors="replace").read()
        if JS_NORM_MARKER in txt:
            nt = re.sub(
                rf"{re.escape(JS_NORM_MARKER)}const _pnqNwNrm=[\s\S]*?const ([A-Za-z_$][\w$]*)=([A-Za-z_$][\w$]*)\._flipSide\?\2\.dstLabel:\2\.srcLabel;return \1!=null&&_pnqNwNrm\(\1\)===_pnqNwNrm\(([A-Za-z_$][\w$]*)\)",
                r"const \1=\2._flipSide?\2.dstLabel:\2.srcLabel;return \1!=null&&String(\1).trim()===\3",
                txt,
            )
            if nt != txt and not dry_run:
                _atomic_write_text(bpath, nt, mode=(os.stat(bpath).st_mode & 0o777) or 0o644)
            if nt != txt:
                restored += 1
    for bak in sorted(glob.glob(_rp(root, "/opt/unetlab/scripts/pnetlab-linkwatchd.py.orig"))):
        tgt = bak[:-5]
        if dry_run:
            log(f"[DRY-RUN] Would restore {bak} -> {tgt}", "INFO")
            restored += 1
            continue
        tmp = f"{tgt}.tmp.{os.getpid()}"
        shutil.copy2(bak, tmp)
        os.chmod(tmp, 0o755)
        os.replace(tmp, tgt)
        os.remove(bak)
        restored += 1
    for js_file in sorted(glob.glob(_rp(root, "/opt/unetlab/html/themes/*/js/pnetlab-network-watcher-enhancements.js"))):
        if os.path.isfile(js_file) and not os.path.exists(js_file + ".orig"):
            if not dry_run:
                os.remove(js_file)
            restored += 1
    log(f"Network Watcher patch rollback complete ({restored} item(s)).", "INFO")
    return True


def main():
    args = sys.argv[1:]
    check_mode = "--check" in args
    dry_run = check_mode or ("--dry-run" in args)
    rollback_mode = "--rollback" in args
    root = "/"
    if "--root" in args:
        i = args.index("--root")
        if i + 1 < len(args):
            root = args[i + 1]

    if rollback_mode:
        sys.exit(0 if rollback(root=root, dry_run=dry_run) else 1)

    ok1 = patch_lab_shell(root=root, dry_run=dry_run, check_mode=check_mode)
    ok2 = patch_watcher_css(root=root, dry_run=dry_run, check_mode=check_mode)
    ok3 = deploy_enhancements_js_and_index(root=root, dry_run=dry_run, check_mode=check_mode)
    ok4 = patch_linkwatch_daemon(root=root, dry_run=dry_run, check_mode=check_mode)

    ok = ok1 and ok2 and ok3 and ok4
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
