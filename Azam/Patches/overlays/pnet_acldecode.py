#!/usr/bin/env python3
"""pnet_acldecode.py — Pure-stdlib multi-vendor Device Tables parser & 5-tuple ACL matcher.

Part of Azam/Patches/ Wave 3 (Topology Overlays -> Device Tables). Zero external dependencies.
Supports:
  - parse_access_lists(raw, os_hint): Cisco IOS/vIOS/IOL/IOS-XE, NX-OS, ASAv (hitcnt=N), EOS, Linux nftables/iptables
  - parse_arp_table(raw, os_hint): IOS/NX-OS/EOS, ASAv, Linux `ip neigh`, VPCS `show arp`
  - parse_nat_table(raw, os_hint): IOS/IOS-XE `show ip nat translations`, ASAv `show xlate`
  - parse_routes_table(raw, os_hint): IOS/IOS-XE/NX-OS/EOS, Linux `ip route`, VPCS `show ip`
  - parse_syslog_acl_lines(lines): %SEC-6-IPACCESSLOGP/NP, %ASA-*-106*, iptables --log-prefix
  - evaluate_acl_match(pkt_fields, acl_before, acl_after, syslog_hits, tap_dropped): Exact / Verified / Predicted / Wire-only
"""

import ipaddress
import json
import re
import sys

PROTO_MAP = {
    "1": "icmp", "icmp": "icmp",
    "6": "tcp", "tcp": "tcp",
    "17": "udp", "udp": "udp",
    "47": "gre", "gre": "gre",
    "50": "esp", "esp": "esp",
    "51": "ah", "ah": "ah",
    "58": "icmpv6", "icmpv6": "icmpv6",
    "88": "eigrp", "eigrp": "eigrp",
    "89": "ospf", "ospf": "ospf",
    "ip": "ip", "ipv4": "ip", "any": "ip",
}

PORT_NAMES = {
    "echo": 7, "discard": 9, "ftp-data": 20, "ftp": 21, "ssh": 22, "telnet": 23,
    "smtp": 25, "time": 37, "domain": 53, "dns": 53, "bootps": 67, "bootpc": 68,
    "tftp": 69, "www": 80, "http": 80, "pop3": 110, "ntp": 123, "netbios-ns": 137,
    "netbios-dgm": 138, "netbios-ss": 139, "imap": 143, "snmp": 161, "snmptrap": 162,
    "bgp": 179, "ldap": 389, "https": 443, "isakmp": 500, "syslog": 514, "rip": 520,
    "ldaps": 636, "non500-isakmp": 4500, "pim-auto-rp": 496,
}

ICMP_TYPE_NAMES = {
    "echo-reply": 0, "unreachable": 3, "source-quench": 4, "redirect": 5,
    "echo": 8, "time-exceeded": 11, "parameter-problem": 12, "timestamp-request": 13,
    "timestamp-reply": 14,
}


def _norm_proto(val):
    s = str(val or "").strip().lower()
    return PROTO_MAP.get(s, s)


def _port_num(tok):
    s = str(tok or "").strip().lower()
    if s.isdigit():
        return int(s)
    return PORT_NAMES.get(s)


def _ip_match(addr_str, spec):
    """Match IPv4 address string against 'any', 'host X', 'X' (bare), 'X Y' (wildcard), or 'X/n' CIDR."""
    if not spec:
        return True
    sp = spec.strip().lower()
    if sp in ("any", "any4", "0.0.0.0/0", "0.0.0.0 255.255.255.255"):
        return True
    try:
        ip = ipaddress.IPv4Address(str(addr_str).strip())
    except Exception:
        return False
    parts = sp.split()
    if len(parts) == 2 and parts[0] == "host":
        try:
            return ip == ipaddress.IPv4Address(parts[1])
        except Exception:
            return False
    if len(parts) == 1:
        if "/" in parts[0]:
            try:
                return ip in ipaddress.IPv4Network(parts[0], strict=False)
            except Exception:
                return False
        try:
            return ip == ipaddress.IPv4Address(parts[0])
        except Exception:
            return False
    if len(parts) == 2:
        try:
            net = ipaddress.IPv4Address(parts[0])
            wc = ipaddress.IPv4Address(parts[1])
            mask = (~int(wc)) & 0xFFFFFFFF
            return (int(ip) & mask) == (int(net) & mask)
        except Exception:
            return False
    return False


def _consume_ip_spec(tokens, idx):
    if idx >= len(tokens):
        return "any", idx
    t = tokens[idx].lower()
    if t in ("any", "any4"):
        return "any", idx + 1
    if t == "host" and idx + 1 < len(tokens):
        return f"host {tokens[idx + 1]}", idx + 2
    if "/" in t and re.match(r"^\d{1,3}(?:\.\d{1,3}){3}/\d{1,2}$", t):
        return t, idx + 1
    if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", t):
        if idx + 1 < len(tokens) and re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", tokens[idx + 1]):
            return f"{t} {tokens[idx + 1]}", idx + 2
        return f"host {t}", idx + 1
    return "any", idx


def _consume_port_op(tokens, idx):
    if idx >= len(tokens):
        return None, idx
    op = tokens[idx].lower()
    if op in ("eq", "gt", "lt", "neq") and idx + 1 < len(tokens):
        # Handle multi-port eq (e.g. eq www 443) until a non-port token appears
        vals = []
        j = idx + 1
        while j < len(tokens):
            pn = _port_num(tokens[j])
            if pn is None:
                break
            vals.append(pn)
            j += 1
            if op != "eq":
                break
        if vals:
            return {"op": op, "ports": vals}, j
    if op == "range" and idx + 2 < len(tokens):
        a, b = _port_num(tokens[idx + 1]), _port_num(tokens[idx + 2])
        if a is not None and b is not None:
            return {"op": "range", "ports": [a, b]}, idx + 3
    return None, idx


def _port_matches(pkt_port, cond):
    if not cond:
        return True
    if pkt_port is None:
        return False
    try:
        p = int(pkt_port)
    except Exception:
        return False
    op = cond["op"]
    ps = cond["ports"]
    if op == "eq":
        return p in ps
    if op == "neq":
        return p != ps[0]
    if op == "gt":
        return p > ps[0]
    if op == "lt":
        return p < ps[0]
    if op == "range":
        return ps[0] <= p <= ps[1]
    return False


def _parse_ios_ace_body(action, body, acl_kind):
    toks = body.split()
    if not toks:
        return None
    rule = {
        "action": action,
        "proto": "ip",
        "src": "any",
        "sport": None,
        "dst": "any",
        "dport": None,
        "established": False,
        "icmp_type": None,
        "icmp_code": None,
        "dscp": None,
        "has_log": False,
    }
    low_toks = [t.lower() for t in toks]
    if "log" in low_toks or "log-input" in low_toks:
        rule["has_log"] = True

    if acl_kind == "standard":
        rule["src"], _ = _consume_ip_spec(toks, 0)
        return rule

    idx = 0
    rule["proto"] = _norm_proto(toks[idx])
    idx += 1
    rule["src"], idx = _consume_ip_spec(toks, idx)
    rule["sport"], idx = _consume_port_op(toks, idx)
    rule["dst"], idx = _consume_ip_spec(toks, idx)
    rule["dport"], idx = _consume_port_op(toks, idx)

    while idx < len(toks):
        t = toks[idx].lower()
        if t == "established":
            rule["established"] = True
            idx += 1
        elif t == "dscp" and idx + 1 < len(toks):
            rule["dscp"] = toks[idx + 1].lower()
            idx += 2
        elif rule["proto"] == "icmp" and t in ICMP_TYPE_NAMES:
            rule["icmp_type"] = ICMP_TYPE_NAMES[t]
            idx += 1
        elif rule["proto"] == "icmp" and t.isdigit() and rule["icmp_type"] is None:
            rule["icmp_type"] = int(t)
            idx += 1
        else:
            idx += 1
    return rule


def parse_access_lists(raw, os_hint=""):
    """Return list of ACL dicts: [{name, kind, os, entries: [{seq, raw, action, hits, ...}]}]."""
    text = raw or ""
    hint = (os_hint or "").lower()
    if "nftables" in hint or "table ip " in text or "table inet " in text:
        return _parse_nftables(text)
    if "Chain " in text and "pkts bytes target" in text:
        return _parse_iptables(text)

    acls = []
    cur = None
    hdr_ios = re.compile(r"^(Standard|Extended)\s+IP\s+access\s+list\s+(\S+)", re.I)
    hdr_nx = re.compile(r"^IP(?:v6)?\s+access\s+list\s+(\S+)", re.I)
    hdr_asa = re.compile(r"^access-list\s+(\S+);\s+\d+\s+elements", re.I)
    ace_ios = re.compile(r"^\s*(\d+)\s+(permit|deny)\s+(.+?)(?:\s+\((\d+)\s+match(?:es)?\))?\s*$", re.I)
    ace_nx = re.compile(r"^\s*(\d+)\s+(permit|deny)\s+(.+?)(?:\s+\[match=(\d+)\])?\s*$", re.I)
    ace_asa = re.compile(r"^access-list\s+(\S+)\s+line\s+(\d+)\s+extended\s+(permit|deny)\s+(.+?)(?:\s+\(hitcnt=(\d+)\))?(?:\s+0x[0-9a-f]+)?\s*$", re.I)

    for ln in text.splitlines():
        s = ln.rstrip()
        if not s.strip():
            continue
        m = hdr_ios.match(s)
        if m:
            cur = {"name": m.group(2), "kind": m.group(1).lower(), "os": hint or "ios", "entries": []}
            acls.append(cur)
            continue
        m = hdr_nx.match(s)
        if m:
            cur = {"name": m.group(1), "kind": "extended", "os": "nxos", "entries": []}
            acls.append(cur)
            continue
        m = hdr_asa.match(s)
        if m:
            cur = {"name": m.group(1), "kind": "extended", "os": "asa", "entries": []}
            acls.append(cur)
            continue
        m = ace_asa.match(s)
        if m:
            name, seq, act, body, hits = m.group(1), int(m.group(2)), m.group(3).lower(), m.group(4), int(m.group(5) or 0)
            if not cur or cur["name"] != name:
                cur = {"name": name, "kind": "extended", "os": "asa", "entries": []}
                acls.append(cur)
            parsed = _parse_ios_ace_body(act, body, "extended") or {"action": act}
            parsed.update({"seq": seq, "hits": hits, "raw": s.strip(), "acl_name": name})
            cur["entries"].append(parsed)
            continue
        if cur is None:
            continue
        m = ace_nx.match(s) if cur.get("os") == "nxos" else ace_ios.match(s)
        if not m and cur.get("os") != "nxos":
            m = ace_nx.match(s)
        if m:
            seq = int(m.group(1))
            act = m.group(2).lower()
            body = m.group(3).strip()
            hits = int(m.group(4) or 0)
            # Strip trailing [match=N] or (N matches) if regex overlapped
            body = re.sub(r"\s+\((\d+)\s+match(?:es)?\)\s*$", "", body, flags=re.I)
            body = re.sub(r"\s+\[match=(\d+)\]\s*$", "", body, flags=re.I)
            parsed = _parse_ios_ace_body(act, body, cur["kind"]) or {"action": act}
            parsed.update({"seq": seq, "hits": hits, "raw": s.strip(), "acl_name": cur["name"]})
            cur["entries"].append(parsed)
    return acls


def _parse_iptables(text):
    acls = []
    cur = None
    row_re = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*(.*)$")
    for ln in text.splitlines():
        mc = re.match(r"^Chain\s+(\S+)\s+\(", ln)
        if mc:
            cur = {"name": mc.group(1), "kind": "extended", "os": "linux", "entries": []}
            acls.append(cur)
            continue
        if cur is None or ln.strip().startswith("pkts"):
            continue
        m = row_re.match(ln)
        if not m:
            continue
        pkts, target, proto, src, dst, extra = int(m.group(1)), m.group(3).lower(), m.group(4), m.group(8), m.group(9), m.group(10)
        act = "permit" if target == "accept" else ("deny" if target in ("drop", "reject") else target)
        dport = None
        md = re.search(r"dpt:(\d+)", extra)
        if md:
            dport = {"op": "eq", "ports": [int(md.group(1))]}
        sport = None
        ms = re.search(r"spt:(\d+)", extra)
        if ms:
            sport = {"op": "eq", "ports": [int(ms.group(1))]}
        cur["entries"].append({
            "seq": len(cur["entries"]) + 1,
            "action": act,
            "proto": _norm_proto(proto if proto != "all" else "ip"),
            "src": src,
            "dst": dst,
            "sport": sport,
            "dport": dport,
            "hits": pkts,
            "has_log": "LOG" in target.upper() or "--log" in extra.lower(),
            "raw": ln.strip(),
            "acl_name": cur["name"],
        })
    return acls


def _parse_nftables(text):
    acls = []
    cur = None
    for ln in text.splitlines():
        mc = re.match(r"^\s*chain\s+(\S+)\s*\{", ln)
        if mc:
            cur = {"name": mc.group(1), "kind": "extended", "os": "linux", "entries": []}
            acls.append(cur)
            continue
        if cur is None or ln.strip() == "}":
            continue
        s = ln.strip()
        if any(k in s for k in ("accept", "drop", "reject", "log")):
            act = "deny" if ("drop" in s or "reject" in s) else ("permit" if "accept" in s else "log")
            mh = re.search(r"packets\s+(\d+)", s)
            ms = re.search(r"ip\s+saddr\s+(\S+)", s)
            md = re.search(r"ip\s+daddr\s+(\S+)", s)
            mp = re.search(r"(tcp|udp)\s+dport\s+(\d+)", s)
            cur["entries"].append({
                "seq": len(cur["entries"]) + 1,
                "action": act,
                "proto": mp.group(1) if mp else ("icmp" if "icmp" in s else "ip"),
                "src": ms.group(1) if ms else "any",
                "dst": md.group(1) if md else "any",
                "sport": None,
                "dport": {"op": "eq", "ports": [int(mp.group(2))]} if mp else None,
                "hits": int(mh.group(1)) if mh else 0,
                "has_log": "log" in s,
                "raw": s,
                "acl_name": cur["name"],
            })
    return acls


def parse_arp_table(raw, os_hint=""):
    """Return [{ip, mac, age, iface, state}]."""
    out = []
    for ln in (raw or "").splitlines():
        s = ln.strip()
        if not s or s.lower().startswith(("protocol", "address", "interface")):
            continue
        # IOS / IOS-XE / EOS: Internet 10.10.1.10 0 2a45.5810.ca07 ARPA GigabitEthernet0/0
        m = re.match(r"^Internet\s+(\d{1,3}(?:\.\d{1,3}){3})\s+(\S+)\s+([0-9a-fA-F.:-]+|Incomplete)\s+\S+\s*(\S*)$", s, re.I)
        if m:
            out.append({"ip": m.group(1), "age": m.group(2), "mac": m.group(3), "iface": m.group(4), "state": "INCOMPLETE" if "incomp" in m.group(3).lower() else "REACHABLE"})
            continue
        # NX-OS: 10.10.1.10 00:01:02 2a45.5810.ca07 Ethernet1/1
        m = re.match(r"^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9:.-]+)\s+([0-9a-fA-F.:-]+|INCOMPLETE)\s+(\S+)", s, re.I)
        if m:
            out.append({"ip": m.group(1), "age": m.group(2), "mac": m.group(3), "iface": m.group(4), "state": "REACHABLE"})
            continue
        # Linux ip neigh: 10.10.1.10 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE
        m = re.match(r"^(\S+)\s+dev\s+(\S+)(?:\s+lladdr\s+([0-9a-fA-F:]+))?\s*(\S*)", s)
        if m and ("." in m.group(1) or ":" in m.group(1)):
            out.append({"ip": m.group(1), "iface": m.group(2), "mac": m.group(3) or "Incomplete", "age": "-", "state": m.group(4) or ""})
            continue
        # VPCS / VPCS-NG: 50:e0:a5:00:26:00  10.10.1.1 expires in 118 seconds
        m = re.match(r"^([0-9a-fA-F:]{17})\s+(\d{1,3}(?:\.\d{1,3}){3})(?:\s+expires\s+in\s+(\d+))?", s)
        if m:
            out.append({"ip": m.group(2), "mac": m.group(1), "age": (m.group(3) + "s") if m.group(3) else "-", "iface": "eth0", "state": "REACHABLE"})
    return out


def parse_nat_table(raw, os_hint=""):
    """Return [{proto, inside_global, inside_local, outside_local, outside_global}]."""
    out = []
    for ln in (raw or "").splitlines():
        s = ln.strip()
        if not s or s.lower().startswith(("pro ", "protocol", "total", "nat ")):
            continue
        m = re.match(r"^(icmp|tcp|udp|esp|gre|---)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", s, re.I)
        if m:
            out.append({
                "proto": m.group(1).lower(),
                "inside_global": m.group(2),
                "inside_local": m.group(3),
                "outside_local": m.group(4),
                "outside_global": m.group(5),
            })
            continue
        # ASAv xlate: NAT from inside:10.0.0.10 to outside:203.0.113.10 flags ...
        m = re.match(r"^(?:TCP|UDP|ICMP)?\s*(?:NAT|PAT)\s+from\s+\S+:(\S+)\s+to\s+\S+:(\S+)", s, re.I)
        if m:
            out.append({
                "proto": "nat",
                "inside_local": m.group(1),
                "inside_global": m.group(2),
                "outside_local": "-",
                "outside_global": "-",
            })
    return out


def parse_routes_table(raw, os_hint=""):
    """Return [{prefix, proto, ad, metric, via, iface, age}]."""
    out = []
    code_map = {"C": "connected", "L": "local", "S": "static", "O": "ospf", "D": "eigrp", "B": "bgp", "R": "rip", "i": "isis"}
    ios_re = re.compile(
        r"^([CSODBRiL])\*?(?:\s+(?:IA|E1|E2|N1|N2|EX|su|L1|L2))?\s+"
        r"(\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?)\s+"
        r"(?:\[(\d+)/(\d+)\]\s+via\s+(\d{1,3}(?:\.\d{1,3}){3})(?:,\s*([^,\s]+))?(?:,\s*(\S+))?|is\s+directly\s+connected,\s*(\S+))?"
    )
    linux_re = re.compile(r"^(\S+)(?:\s+via\s+(\S+))?\s+dev\s+(\S+)(?:\s+proto\s+(\S+))?(?:.*\bmetric\s+(\d+))?")
    vpcs_ip_re = re.compile(r"IP/MASK\s*:\s*(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})", re.I)
    vpcs_gw_re = re.compile(r"GATEWAY\s*:\s*(\d{1,3}(?:\.\d{1,3}){3})", re.I)

    vpcs_ip, vpcs_gw = None, None
    for ln in (raw or "").splitlines():
        s = ln.rstrip()
        if not s.strip():
            continue
        mi = vpcs_ip_re.search(s)
        if mi:
            vpcs_ip = mi.group(1)
            continue
        mg = vpcs_gw_re.search(s)
        if mg:
            vpcs_gw = mg.group(1)
            continue
        m = ios_re.match(s)
        if m:
            proto = code_map.get(m.group(1), m.group(1))
            pfx = m.group(2)
            if m.group(3):
                out.append({
                    "prefix": pfx, "proto": proto, "ad": int(m.group(3)), "metric": int(m.group(4)),
                    "via": m.group(5) or "", "age": m.group(6) or "", "iface": m.group(7) or "",
                })
            elif m.group(8):
                out.append({
                    "prefix": pfx, "proto": proto, "ad": 0, "metric": 0,
                    "via": "direct", "age": "", "iface": m.group(8),
                })
            else:
                out.append({"prefix": pfx, "proto": proto, "ad": None, "metric": None, "via": "", "age": "", "iface": ""})
            continue
        # Linux ip route
        ml = linux_re.match(s.strip())
        if ml and ("/" in ml.group(1) or ml.group(1) == "default"):
            pfx = "0.0.0.0/0" if ml.group(1) == "default" else ml.group(1)
            out.append({
                "prefix": pfx, "proto": ml.group(4) or ("connected" if not ml.group(2) else "static"),
                "ad": None, "metric": int(ml.group(5)) if ml.group(5) else None,
                "via": ml.group(2) or "direct", "iface": ml.group(3), "age": "",
            })
    if vpcs_ip:
        out.append({"prefix": vpcs_ip, "proto": "connected", "ad": 0, "metric": 0, "via": "direct", "iface": "eth0", "age": ""})
    if vpcs_gw and vpcs_gw != "0.0.0.0":
        out.append({"prefix": "0.0.0.0/0", "proto": "static", "ad": 1, "metric": 0, "via": vpcs_gw, "iface": "eth0", "age": ""})
    # Fallback to pnet_routeoverlay.parse_route_table if nothing matched
    if not out:
        try:
            import pnet_routeoverlay
            for r in pnet_routeoverlay.parse_route_table(raw):
                out.append({
                    "prefix": r.get("prefix", ""), "proto": r.get("proto", ""),
                    "ad": None, "metric": None, "via": r.get("via", ""), "iface": "", "age": "",
                })
        except Exception:
            pass
    return out


def parse_syslog_acl_lines(lines):
    """Parse IOS %SEC-6-IPACCESSLOGP/NP, ASA %ASA-*-106*, and iptables LOG lines."""
    hits = []
    ios_re = re.compile(
        r"%SEC-6-IPACCESSLOG(?:P|NP):\s+list\s+(\S+)\s+(permitted|denied)\s+(\S+)\s+"
        r"(\d{1,3}(?:\.\d{1,3}){3})(?:\((\d+)\))?\s*->\s*(\d{1,3}(?:\.\d{1,3}){3})(?:\((\d+)\))?,\s*(\d+)\s+packet",
        re.I,
    )
    asa_re = re.compile(
        r"%ASA-\d-106\d+:\s+(Deny|Permit)\s+(\S+)\s+src\s+\S+:(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d+))?\s+dst\s+\S+:(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d+))?",
        re.I,
    )
    ipt_re = re.compile(
        r"SRC=(\d{1,3}(?:\.\d{1,3}){3})\s+DST=(\d{1,3}(?:\.\d{1,3}){3}).*?PROTO=(\S+)(?:.*?SPT=(\d+))?(?:.*?DPT=(\d+))?",
        re.I,
    )
    for item in lines or []:
        ln = item.get("raw", "") if isinstance(item, dict) else str(item)
        ts = item.get("ts") if isinstance(item, dict) else None
        m = ios_re.search(ln)
        if m:
            hits.append({
                "acl_name": m.group(1),
                "action": "permit" if m.group(2).lower().startswith("perm") else "deny",
                "proto": _norm_proto(m.group(3)),
                "src_ip": m.group(4),
                "sport": int(m.group(5)) if m.group(5) else None,
                "dst_ip": m.group(6),
                "dport": int(m.group(7)) if m.group(7) else None,
                "count": int(m.group(8)),
                "ts": ts,
                "raw": ln.strip(),
            })
            continue
        m = asa_re.search(ln)
        if m:
            hits.append({
                "acl_name": "",
                "action": "permit" if m.group(1).lower() == "permit" else "deny",
                "proto": _norm_proto(m.group(2)),
                "src_ip": m.group(3),
                "sport": int(m.group(4)) if m.group(4) else None,
                "dst_ip": m.group(5),
                "dport": int(m.group(6)) if m.group(6) else None,
                "count": 1,
                "ts": ts,
                "raw": ln.strip(),
            })
            continue
        m = ipt_re.search(ln)
        if m and ("deny" in ln.lower() or "drop" in ln.lower() or "acl" in ln.lower() or "permit" in ln.lower()):
            hits.append({
                "acl_name": "iptables",
                "action": "deny" if ("deny" in ln.lower() or "drop" in ln.lower()) else "permit",
                "proto": _norm_proto(m.group(3)),
                "src_ip": m.group(1),
                "sport": int(m.group(4)) if m.group(4) else None,
                "dst_ip": m.group(2),
                "dport": int(m.group(5)) if m.group(5) else None,
                "count": 1,
                "ts": ts,
                "raw": ln.strip(),
            })
    return hits


def _ace_matches_pkt(entry, pkt):
    p_proto = _norm_proto(pkt.get("proto") or pkt.get("ip_proto"))
    e_proto = _norm_proto(entry.get("proto") or "ip")
    if e_proto != "ip" and p_proto and e_proto != p_proto:
        return False
    if not _ip_match(pkt.get("src_ip") or "", entry.get("src", "any")):
        return False
    if entry.get("dst") and not _ip_match(pkt.get("dst_ip") or "", entry.get("dst", "any")):
        return False
    if entry.get("sport") and not _port_matches(pkt.get("sport"), entry.get("sport")):
        return False
    if entry.get("dport") and not _port_matches(pkt.get("dport"), entry.get("dport")):
        return False
    if entry.get("established"):
        flags = str(pkt.get("tcp_flags") or "").upper()
        if "A" not in flags and "R" not in flags:
            return False
    if entry.get("icmp_type") is not None and p_proto == "icmp":
        if pkt.get("icmp_type") is not None and int(pkt["icmp_type"]) != int(entry["icmp_type"]):
            return False
    return True


def evaluate_acl_match(pkt_fields, acl_after, acl_before=None, syslog_hits=None, tap_dropped=False):
    """Evaluate 5-tuple against parsed ACLs and return {confidence, acl_name, seq, action, delta_hits, raw, reason}."""
    if not acl_after:
        return {
            "confidence": "Wire-only",
            "acl_name": "",
            "seq": None,
            "action": "drop" if tap_dropped else "unknown",
            "delta_hits": None,
            "raw": "",
            "reason": "No readable ACL table on device (wire-only observation)." if not tap_dropped else "No ACL table; TAP observed ingress without egress.",
        }

    pkt = dict(pkt_fields or {})
    p_proto = _norm_proto(pkt.get("proto") or pkt.get("ip_proto"))

    # 1. Exact: syslog hit matching (src, dst, proto, ports)
    for sh in parse_syslog_acl_lines(syslog_hits) if (syslog_hits and isinstance(syslog_hits[0], (str, dict)) and "src_ip" not in (syslog_hits[0] if isinstance(syslog_hits[0], dict) else {})) else (syslog_hits or []):
        if sh.get("src_ip") == pkt.get("src_ip") and sh.get("dst_ip") == pkt.get("dst_ip"):
            if _norm_proto(sh.get("proto")) == p_proto or not p_proto:
                if (sh.get("dport") is None or pkt.get("dport") is None or int(sh["dport"]) == int(pkt["dport"])):
                    # Try linking back to matching ACE line for seq/raw display
                    matched_seq, matched_raw = None, sh.get("raw", "")
                    for acl in acl_after:
                        if sh.get("acl_name") and acl["name"] != sh["acl_name"]:
                            continue
                        for e in acl.get("entries", []):
                            if _ace_matches_pkt(e, pkt):
                                matched_seq = e.get("seq")
                                matched_raw = e.get("raw", matched_raw)
                                break
                    return {
                        "confidence": "Exact",
                        "acl_name": sh.get("acl_name", ""),
                        "seq": matched_seq,
                        "action": sh.get("action", ""),
                        "delta_hits": sh.get("count", 1),
                        "raw": matched_raw,
                        "reason": "Matched live ACL syslog log hit.",
                    }

    # Build lookup of previous hit counts keyed by (acl_name, seq)
    before_hits = {}
    for acl in acl_before or []:
        for e in acl.get("entries", []):
            before_hits[(acl["name"], e.get("seq"))] = int(e.get("hits") or 0)

    # 2. Deterministic first-match ACE scan across ACLs
    best = None
    for acl in acl_after:
        for e in acl.get("entries", []):
            if _ace_matches_pkt(e, pkt):
                key = (acl["name"], e.get("seq"))
                delta = None
                if key in before_hits:
                    delta = int(e.get("hits") or 0) - before_hits[key]
                cand = {
                    "acl_name": acl["name"],
                    "seq": e.get("seq"),
                    "action": e.get("action"),
                    "delta_hits": delta,
                    "hits": int(e.get("hits") or 0),
                    "raw": e.get("raw", ""),
                }
                # Prefer an ACE with positive hit delta, then deny matching tap_dropped, then first hit
                if delta is not None and delta > 0:
                    conf = "Verified"
                    reason = f"Counter incremented +{delta} hit(s)" + (" and TAP confirmed drop." if (tap_dropped and e.get("action") == "deny") else ".")
                    return {**cand, "confidence": conf, "reason": reason}
                if best is None:
                    best = cand
                elif tap_dropped and e.get("action") == "deny" and best.get("action") != "deny":
                    best = cand
                break  # first match per ACL

    if best is not None:
        if tap_dropped and best.get("action") == "deny":
            return {**best, "confidence": "Verified", "reason": "Deny ACE matches 5-tuple and TAP confirmed no egress."}
        return {**best, "confidence": "Predicted", "reason": "Deterministic 5-tuple ACE match (no counter delta yet)."}

    return {
        "confidence": "Predicted",
        "acl_name": acl_after[0]["name"],
        "seq": None,
        "action": "deny",
        "delta_hits": 0,
        "raw": "implicit deny any any",
        "reason": "No explicit ACE matched — implicit deny applies.",
    }


def _selftest():
    ios_acl = """Extended IP access list BLOCK-WEB
    10 permit icmp 10.10.1.0 0.0.0.255 any echo (4 matches)
    20 permit tcp 10.10.1.0 0.0.0.255 any established (2 matches)
    30 deny tcp host 10.10.1.10 host 10.10.2.10 range 80 443 log (3 matches)
    40 permit ip any any (10 matches)
Standard IP access list MGMT
    10 permit 192.168.1.0 0.0.0.255 (12 matches)
"""
    ios_acl_before = ios_acl.replace("(3 matches)", "(2 matches)")
    acls_after = parse_access_lists(ios_acl, "ios")
    acls_before = parse_access_lists(ios_acl_before, "ios")
    assert len(acls_after) == 2 and len(acls_after[0]["entries"]) == 4
    assert acls_after[0]["entries"][2]["hits"] == 3 and acls_after[0]["entries"][2]["has_log"] is True

    # 1. Verified via counter delta +1
    pkt_web = {"proto": "tcp", "src_ip": "10.10.1.10", "dst_ip": "10.10.2.10", "dport": 443, "tcp_flags": "S"}
    m1 = evaluate_acl_match(pkt_web, acls_after, acls_before, tap_dropped=True)
    assert m1["confidence"] == "Verified" and m1["seq"] == 30 and m1["action"] == "deny" and m1["delta_hits"] == 1

    # 2. Exact via syslog hit
    syslogs = ["Dec 31 10:00:00 R1 %SEC-6-IPACCESSLOGP: list BLOCK-WEB denied tcp 10.10.1.10(54321) -> 10.10.2.10(443), 1 packet"]
    m2 = evaluate_acl_match(pkt_web, acls_after, acls_before, syslog_hits=syslogs, tap_dropped=True)
    assert m2["confidence"] == "Exact" and m2["seq"] == 30 and m2["action"] == "deny"

    # 3. Established TCP skips deny line? No, hits seq 20 first!
    pkt_est = {"proto": "tcp", "src_ip": "10.10.1.10", "dst_ip": "10.10.2.10", "dport": 443, "tcp_flags": "SA"}
    m3 = evaluate_acl_match(pkt_est, acls_after)
    assert m3["confidence"] == "Predicted" and m3["seq"] == 20 and m3["action"] == "permit"

    # 4. Wire-only on empty ACLs
    m4 = evaluate_acl_match(pkt_web, [], tap_dropped=True)
    assert m4["confidence"] == "Wire-only" and m4["action"] == "drop"

    # 5. ASAv hitcnt
    asa_acl = """access-list OUTSIDE; 2 elements; name hash: 0x1234
access-list OUTSIDE line 1 extended permit icmp any any (hitcnt=5) 0xabc
access-list OUTSIDE line 2 extended deny tcp any host 10.10.2.10 eq www (hitcnt=9) 0xdef
"""
    ap = parse_access_lists(asa_acl, "asa")
    assert len(ap) == 1 and ap[0]["entries"][1]["hits"] == 9 and ap[0]["entries"][1]["dport"]["ports"] == [80]

    # 6. NX-OS [match=N]
    nx_acl = """IP access list TEST-NX
    10 permit tcp any any eq 22 [match=7]
"""
    np = parse_access_lists(nx_acl, "nxos")
    assert np[0]["entries"][0]["hits"] == 7

    # 7. Linux iptables
    ipt = """Chain FORWARD (policy ACCEPT)
 pkts bytes target     prot opt in     out     source               destination
    4   240 DROP       tcp  --  *      *       10.10.1.10           10.10.2.10           tcp dpt:443
"""
    lp = parse_access_lists(ipt, "linux")
    assert lp[0]["entries"][0]["action"] == "deny" and lp[0]["entries"][0]["hits"] == 4

    # 8. ARP + NAT + Routes
    arps = parse_arp_table("Protocol Address Age (min) Hardware Addr Type Interface\nInternet 10.10.1.10 0 2a45.5810.ca07 ARPA GigabitEthernet0/0\n")
    assert len(arps) == 1 and arps[0]["ip"] == "10.10.1.10"
    nats = parse_nat_table("Pro Inside global Inside local Outside local Outside global\nicmp 203.0.113.1:5 10.10.1.10:5 10.10.2.10:5 10.10.2.10:5\n")
    assert len(nats) == 1 and nats[0]["inside_global"] == "203.0.113.1:5"
    rts = parse_routes_table("C    10.10.1.0/24 is directly connected, GigabitEthernet0/0\nO    10.10.2.0/24 [110/20] via 10.10.1.2, 00:05:10, GigabitEthernet0/0\n")
    assert len(rts) == 2 and rts[1]["metric"] == 20 and rts[1]["ad"] == 110

    # 9. nftables
    nft = "table ip filter {\n  chain forward {\n    ip saddr 10.10.1.10 tcp dport 443 counter packets 6 bytes 360 drop\n  }\n}\n"
    nfp = parse_access_lists(nft, "linux")
    assert len(nfp) == 1 and nfp[0]["entries"][0]["hits"] == 6 and nfp[0]["entries"][0]["action"] == "deny"

    # 10. Standard ACL CIDR notation
    std_cidr = """Standard IP access list BRANCH-NET
    10 permit 10.10.1.0/24 (1 match)
"""
    sc = parse_access_lists(std_cidr, "ios")
    assert len(sc) == 1 and sc[0]["entries"][0]["src"] == "10.10.1.0/24"
    m_sc_hit = evaluate_acl_match({"proto": "ip", "src_ip": "10.10.1.42", "dst_ip": "8.8.8.8"}, sc)
    assert m_sc_hit["seq"] == 10 and m_sc_hit["action"] == "permit"
    m_sc_miss = evaluate_acl_match({"proto": "ip", "src_ip": "192.168.1.1", "dst_ip": "8.8.8.8"}, sc)
    assert m_sc_miss["seq"] is None and m_sc_miss["action"] == "deny"

    print(json.dumps({"selftest": "PASS", "cases": 10}))


def main():
    if "--selftest" in sys.argv:
        _selftest()
        return
    if "--parse-tables" in sys.argv:
        payload = json.loads(sys.stdin.read() or "{}")
        os_hint = payload.get("os_hint", "")
        routes = parse_routes_table(payload.get("raw_routes", ""), os_hint)
        arp = parse_arp_table(payload.get("raw_arp", ""), os_hint)
        nat = parse_nat_table(payload.get("raw_nat", ""), os_hint)
        acls = parse_access_lists(payload.get("raw_acl", ""), os_hint)
        acl_match = None
        if payload.get("pkt_fields"):
            acl_match = evaluate_acl_match(
                payload.get("pkt_fields"),
                acls,
                acl_before=payload.get("acl_before"),
                syslog_hits=payload.get("syslog_hits"),
                tap_dropped=bool(payload.get("tap_dropped")),
            )
        print(json.dumps({
            "routes": routes,
            "arp": arp,
            "nat": nat,
            "acls": acls,
            "acl_match": acl_match,
        }))
        return
    print("Usage: pnet_acldecode.py --selftest | --parse-tables", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
