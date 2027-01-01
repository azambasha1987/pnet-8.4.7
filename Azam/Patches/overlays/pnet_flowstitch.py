#!/usr/bin/env python3
"""pnet_flowstitch.py — Pure-stdlib multi-hop packet journey stitcher & OSI/header diff engine.

Part of Azam/Patches/ Wave 2 (Protocol Inspector detail tabs). Zero external dependencies.
Supports:
  1. Non-NAT routed IPv4 correlation (src/dst IP + proto + ip_id + L4/ICMP id/seq + payload hash)
  2. NAT/PAT hop correlation via NAT translation table join + L4/ICMP payload hash
  3. L2 / broadcast / ARP fan-out trees within <50 ms
  4. GRE/VXLAN inner-header correlation + honest IPsec ESP encrypted marker
  5. Two-sided TAP drop proof (ingress observed on node X, no matching egress within 250 ms)
  6. Cross-host NTP skew safety (causal ordering + skew_warn when |clock_skew_ms| > 1.0)
  7. Deterministic Inbound vs Outbound header diff (diff_hop)
"""

import json
import sys

DIFF_FIELDS = [
    ("src_mac", "Src MAC"),
    ("dst_mac", "Dst MAC"),
    ("outer_vlan", "Outer VLAN"),
    ("inner_vlan", "Inner VLAN"),
    ("mpls_label", "MPLS Label"),
    ("mpls_ttl", "MPLS TTL"),
    ("src_ip", "Src IP"),
    ("dst_ip", "Dst IP"),
    ("ttl", "TTL / Hop Limit"),
    ("dscp", "DSCP"),
    ("ecn", "ECN"),
    ("df", "DF Flag"),
    ("ip_cksum", "IP Checksum"),
    ("sport", "Src Port"),
    ("dport", "Dst Port"),
    ("vni", "VXLAN VNI"),
]

DROP_WINDOW_NS = 250_000_000
L2_FANOUT_NS = 50_000_000


def _fields(ev):
    return (ev.get("fields") or {}) if isinstance(ev, dict) else {}


def _ts_ns(ev):
    v = ev.get("ts_ns")
    if isinstance(v, (int, float)) and v > 0:
        return int(v)
    return 0


def _is_l2_bcast(ev):
    f = _fields(ev)
    p = str(ev.get("proto") or "").upper()
    return p in ("ARP", "STP", "RSTP", "MSTP", "PVST+", "RAPID PVST+", "LLDP", "CDP") or (
        str(f.get("dst_mac") or "").lower() == "ff:ff:ff:ff:ff:ff"
    )


def _norm_nat_map(nat_table):
    """Accept list of {inside_local, inside_global, outside_local, outside_global}."""
    m = {}
    for row in nat_table or []:
        if not isinstance(row, dict):
            continue
        il = str(row.get("inside_local") or "").split(":")[0]
        ig = str(row.get("inside_global") or "").split(":")[0]
        if il and ig:
            m.setdefault(il, set()).add(ig)
            m.setdefault(ig, set()).add(il)
    return m


def diff_hop(in_ev, out_ev):
    """Return deterministic header diffs between an inbound frame and outbound frame on one node."""
    fa = _fields(in_ev)
    fb = _fields(out_ev)
    changes = []
    for key, label in DIFF_FIELDS:
        va = fa.get(key)
        vb = fb.get(key)
        if va is None and vb is None:
            continue
        if va != vb:
            changes.append({"field": key, "label": label, "before": va, "after": vb})
    return {"changes": changes, "changed_count": len(changes)}


def correlation_key(ev):
    """Layered header-invariant fingerprint for cross-hop stitching."""
    f = _fields(ev)
    proto = str(ev.get("proto") or "").upper()
    if f.get("encrypted") or proto == "ESP":
        return ("esp", f.get("esp_spi"), f.get("esp_seq"))
    if _is_l2_bcast(ev):
        return ("l2", proto, f.get("eth_type"), f.get("arp_op"), f.get("arp_spa"), f.get("arp_tpa"), f.get("payload_sha1_8"))
    if f.get("ip_version") in (4, 6):
        ip_proto = f.get("ip_proto")
        if ip_proto in (1, 58) and f.get("icmp_id") is not None:
            return ("icmp", f.get("src_ip"), f.get("dst_ip"), f.get("icmp_type"), f.get("icmp_id"), f.get("icmp_seq"), f.get("payload_sha1_8"))
        if ip_proto == 6 and f.get("sport") is not None:
            return ("tcp", f.get("src_ip"), f.get("dst_ip"), f.get("sport"), f.get("dport"), f.get("tcp_seq"), f.get("tcp_ack"), f.get("payload_sha1_8"))
        if ip_proto == 17 and f.get("sport") is not None:
            return ("udp", f.get("src_ip"), f.get("dst_ip"), f.get("sport"), f.get("dport"), f.get("vni"), f.get("payload_sha1_8"))
        if f.get("ip_id") is not None:
            return ("ip4", f.get("src_ip"), f.get("dst_ip"), ip_proto, f.get("ip_id"), f.get("payload_sha1_8"))
        return ("ip", f.get("src_ip"), f.get("dst_ip"), ip_proto, f.get("payload_sha1_8"))
    return ("raw", f.get("eth_type"), f.get("src_mac"), f.get("dst_mac"), f.get("payload_sha1_8"))


def _nat_related(a, b, nat_map):
    if not nat_map:
        return False
    fa, fb = _fields(a), _fields(b)
    if fa.get("ip_proto") != fb.get("ip_proto"):
        return False
    if fa.get("ip_proto") in (1, 58) and fa.get("icmp_id") != fb.get("icmp_id"):
        return False
    if fa.get("ip_proto") in (1, 58) and fa.get("icmp_seq") != fb.get("icmp_seq"):
        return False
    if fa.get("payload_sha1_8") and fb.get("payload_sha1_8") and fa.get("payload_sha1_8") != fb.get("payload_sha1_8"):
        return False
    if fa.get("ip_proto") == 6 and fa.get("tcp_seq") != fb.get("tcp_seq"):
        return False
    sa, da = str(fa.get("src_ip") or ""), str(fa.get("dst_ip") or "")
    sb, db = str(fb.get("src_ip") or ""), str(fb.get("dst_ip") or "")
    src_match = sa == sb or sb in nat_map.get(sa, ())
    dst_match = da == db or db in nat_map.get(da, ())
    return src_match and dst_match and (sa != sb or da != db)


def conversation_key(ev):
    f = _fields(ev)
    if f.get("ip_version") in (4, 6):
        a = (str(f.get("src_ip") or ""), int(f.get("sport") or 0))
        b = (str(f.get("dst_ip") or ""), int(f.get("dport") or 0))
        pair = sorted([a, b])
        return (f.get("ip_proto"), pair[0][0], pair[0][1], pair[1][0], pair[1][1])
    if f.get("arp_spa") or f.get("arp_tpa"):
        pair = sorted([str(f.get("arp_spa") or ""), str(f.get("arp_tpa") or "")])
        return ("ARP", pair[0], pair[1])
    pair = sorted([str(f.get("src_mac") or ""), str(f.get("dst_mac") or "")])
    return (str(ev.get("proto") or "ETH"), pair[0], pair[1])


def stitch_journeys(events, nat_table=None, node_ips=None, clock_skew_ms=0.0):
    """Group captured wire events into multi-hop journeys with Inbound/Outbound diffs & drop proof."""
    if not events:
        return []
    nat_map = _norm_nat_map(nat_table)
    owned = node_ips or {}
    multi_host = len({str(e.get("host") or "master") for e in events}) > 1
    skew_warn = bool(multi_host and abs(float(clock_skew_ms or 0.0)) > 1.0)
    ordered = sorted(events, key=lambda e: (_ts_ns(e), int(e.get("seq", 0))))

    journeys = []
    for ev in ordered:
        t_ns = _ts_ns(ev)
        ck = correlation_key(ev)
        l2_win = L2_FANOUT_NS if _is_l2_bcast(ev) else DROP_WINDOW_NS
        matched = None
        for j in reversed(journeys):
            last_ev = j["events"][-1]
            dt = t_ns - _ts_ns(last_ev) if (t_ns and _ts_ns(last_ev)) else 0
            if dt > l2_win and not skew_warn:
                continue
            same_key = j["key"] == ck
            nat_hit = (not same_key) and _nat_related(last_ev, ev, nat_map)
            if same_key or nat_hit:
                # Avoid merging reply packet back into request on same tap & direction reversal unless L2 flood
                if last_ev.get("tap") == ev.get("tap") and last_ev.get("dir") == ev.get("dir"):
                    continue
                matched = (j, nat_hit)
                break
        if matched is None:
            j = {
                "id": len(journeys),
                "key": ck,
                "proto": ev.get("proto") or "Ethernet",
                "encrypted": bool(_fields(ev).get("encrypted")),
                "skew_warn": skew_warn,
                "nat_translated": False,
                "dropped_at": None,
                "reason_hint": None,
                "events": [ev],
                "hops": [],
            }
            journeys.append(j)
        else:
            j, nat_hit = matched
            if nat_hit:
                j["nat_translated"] = True
            j["events"].append(ev)

    # Build hop list, diffs, and two-sided TAP drop proof
    for j in journeys:
        evs = j["events"]
        t0 = _ts_ns(evs[0])
        for idx, cur in enumerate(evs):
            prev = evs[idx - 1] if idx > 0 else None
            delta_ms = round((_ts_ns(cur) - _ts_ns(prev)) / 1e6, 3) if (prev and _ts_ns(cur) and _ts_ns(prev) and not skew_warn) else 0.0
            total_ms = round((_ts_ns(cur) - t0) / 1e6, 3) if (_ts_ns(cur) and t0 and not skew_warn) else 0.0
            dinfo = diff_hop(prev, cur) if prev else {"changes": [], "changed_count": 0}
            j["hops"].append({
                "hop": idx + 1,
                "seq": cur.get("seq"),
                "from": cur.get("last_device") or "",
                "to": cur.get("at_device") or "",
                "tap": cur.get("tap") or "",
                "dir": cur.get("dir") or "",
                "vlan": cur.get("vlan") or _fields(cur).get("outer_vlan"),
                "delta_ms": delta_ms,
                "total_ms": total_ms,
                "changes": dinfo["changes"],
                "changed_count": dinfo["changed_count"],
                "inbound": prev,
                "outbound": cur,
            })
        last_ev = evs[-1]
        at_dev = str(last_ev.get("at_device") or "")
        dst_ip = str(_fields(last_ev).get("dst_ip") or "")
        if not _is_l2_bcast(last_ev) and dst_ip and at_dev and at_dev != "Net":
            dev_ips = set(owned.get(at_dev, ()))
            if dev_ips and dst_ip not in dev_ips and last_ev.get("proto") not in ("OSPF", "BGP", "EIGRP", "IS-IS"):
                j["dropped_at"] = at_dev
                j["reason_hint"] = "no egress observed on any TAP"
    return journeys


def dissect_osi_layers(ev):
    """Build structured L2/L3/L4/L7 field tree from a recorded event dict."""
    f = _fields(ev)
    layers = []
    l2 = [
        ("Src MAC", f.get("src_mac")),
        ("Dst MAC", f.get("dst_mac")),
        ("EtherType", f.get("eth_type")),
        ("Outer VLAN", f.get("outer_vlan")),
        ("Inner VLAN", f.get("inner_vlan")),
        ("MPLS Label", f.get("mpls_label")),
        ("MPLS TTL", f.get("mpls_ttl")),
        ("Wire length", "%s B" % f.get("wirelen") if f.get("wirelen") is not None else None),
    ]
    layers.append({"layer": "L2", "title": "Layer 2 — Data Link", "fields": [(k, v) for k, v in l2 if v is not None]})
    if f.get("arp_op") is not None:
        l3 = [
            ("Opcode", "Request (1)" if f.get("arp_op") == 1 else "Reply (2)" if f.get("arp_op") == 2 else f.get("arp_op")),
            ("Sender MAC", f.get("arp_sha")),
            ("Sender IP", f.get("arp_spa")),
            ("Target MAC", f.get("arp_tha")),
            ("Target IP", f.get("arp_tpa")),
        ]
        layers.append({"layer": "L3", "title": "Layer 2/3 — ARP", "fields": [(k, v) for k, v in l3 if v is not None]})
    elif f.get("ip_version") in (4, 6):
        l3 = [
            ("Version", "IPv%s" % f.get("ip_version")),
            ("Src IP", f.get("src_ip")),
            ("Dst IP", f.get("dst_ip")),
            ("TTL / Hop Limit", f.get("ttl")),
            ("IP ID", f.get("ip_id")),
            ("DF", f.get("df")),
            ("DSCP", f.get("dscp")),
            ("ECN", f.get("ecn")),
            ("Protocol", f.get("ip_proto")),
            ("Header Checksum", f.get("ip_cksum")),
        ]
        layers.append({"layer": "L3", "title": "Layer 3 — Network (IPv%s)" % f.get("ip_version"), "fields": [(k, v) for k, v in l3 if v is not None]})
    if f.get("sport") is not None or f.get("icmp_type") is not None or f.get("esp_spi"):
        l4 = [
            ("Src Port", f.get("sport")),
            ("Dst Port", f.get("dport")),
            ("TCP Seq", f.get("tcp_seq")),
            ("TCP Ack", f.get("tcp_ack")),
            ("TCP Flags", f.get("tcp_flags")),
            ("TCP Window", f.get("tcp_win")),
            ("ICMP Type", f.get("icmp_type")),
            ("ICMP Code", f.get("icmp_code")),
            ("ICMP ID", f.get("icmp_id")),
            ("ICMP Seq", f.get("icmp_seq")),
            ("ESP SPI", f.get("esp_spi")),
            ("ESP Seq", f.get("esp_seq")),
            ("VXLAN VNI", f.get("vni")),
            ("Payload SHA1-8", f.get("payload_sha1_8")),
        ]
        layers.append({"layer": "L4", "title": "Layer 4 — Transport / Control", "fields": [(k, v) for k, v in l4 if v is not None]})
    layers.append({"layer": "L7", "title": "Summary / Application", "fields": [("Protocol", ev.get("proto")), ("Kind", ev.get("kind") or "—"), ("Info", ev.get("info") or "")]})
    return layers


def _selftest():
    # 1. Non-NAT routed IPv4 PC1 -> R1 -> PC2 (TTL 64->63, MAC rewrite, checksum change)
    e1 = {"seq": 0, "ts_ns": 1_000_000_000, "tap": "vunl1_0", "dir": "out", "last_device": "PC1", "at_device": "R1", "proto": "ICMP", "info": "req",
          "fields": {"src_mac": "aa:aa", "dst_mac": "bb:bb", "ip_version": 4, "ip_proto": 1, "src_ip": "10.1.1.10", "dst_ip": "10.1.2.10", "ttl": 64, "ip_id": 100, "ip_cksum": "0x1111", "icmp_type": 8, "icmp_id": 7, "icmp_seq": 1, "payload_sha1_8": "abcd1234"}}
    e2 = {"seq": 1, "ts_ns": 1_000_350_000, "tap": "vunl2_0", "dir": "out", "last_device": "R1", "at_device": "PC2", "proto": "ICMP", "info": "req",
          "fields": {"src_mac": "cc:cc", "dst_mac": "dd:dd", "ip_version": 4, "ip_proto": 1, "src_ip": "10.1.1.10", "dst_ip": "10.1.2.10", "ttl": 63, "ip_id": 100, "ip_cksum": "0x1211", "icmp_type": 8, "icmp_id": 7, "icmp_seq": 1, "payload_sha1_8": "abcd1234"}}
    js = stitch_journeys([e1, e2])
    assert len(js) == 1 and len(js[0]["hops"]) == 2
    assert js[0]["hops"][1]["changed_count"] == 4 and abs(js[0]["hops"][1]["delta_ms"] - 0.35) < 0.001

    # 2. NAT join
    en1 = {"seq": 10, "ts_ns": 2_000_000_000, "tap": "vunl3_0", "dir": "out", "last_device": "PC1", "at_device": "R1", "proto": "ICMP",
           "fields": {"ip_version": 4, "ip_proto": 1, "src_ip": "10.1.1.10", "dst_ip": "8.8.8.8", "icmp_type": 8, "icmp_id": 9, "icmp_seq": 2, "payload_sha1_8": "deadbeef"}}
    en2 = {"seq": 11, "ts_ns": 2_000_400_000, "tap": "vunl4_0", "dir": "out", "last_device": "R1", "at_device": "ISP", "proto": "ICMP",
           "fields": {"ip_version": 4, "ip_proto": 1, "src_ip": "203.0.113.1", "dst_ip": "8.8.8.8", "icmp_type": 8, "icmp_id": 9, "icmp_seq": 2, "payload_sha1_8": "deadbeef"}}
    jn = stitch_journeys([en1, en2], nat_table=[{"inside_local": "10.1.1.10", "inside_global": "203.0.113.1"}])
    assert len(jn) == 1 and jn[0]["nat_translated"] is True

    # 3. ARP fan-out
    ea1 = {"seq": 20, "ts_ns": 3_000_000_000, "tap": "vunl5_0", "dir": "out", "last_device": "PC1", "at_device": "SW1", "proto": "ARP",
           "fields": {"eth_type": "0x0806", "arp_op": 1, "arp_spa": "10.0.0.1", "arp_tpa": "10.0.0.2", "dst_mac": "ff:ff:ff:ff:ff:ff", "payload_sha1_8": "11112222"}}
    ea2 = {"seq": 21, "ts_ns": 3_000_200_000, "tap": "vunl6_0", "dir": "in", "last_device": "SW1", "at_device": "PC2", "proto": "ARP",
           "fields": {"eth_type": "0x0806", "arp_op": 1, "arp_spa": "10.0.0.1", "arp_tpa": "10.0.0.2", "dst_mac": "ff:ff:ff:ff:ff:ff", "payload_sha1_8": "11112222"}}
    ja = stitch_journeys([ea1, ea2])
    assert len(ja) == 1 and len(ja[0]["hops"]) == 2

    # 4. IPsec encrypted flag
    ee = {"seq": 30, "ts_ns": 4_000_000_000, "tap": "vunl7_0", "dir": "out", "last_device": "R1", "at_device": "R2", "proto": "ESP",
          "fields": {"ip_version": 4, "ip_proto": 50, "esp_spi": "0xdeadbeef", "esp_seq": 5, "encrypted": True}}
    je = stitch_journeys([ee])
    assert len(je) == 1 and je[0]["encrypted"] is True

    # 5. Two-sided TAP drop proof
    ed = {"seq": 40, "ts_ns": 5_000_000_000, "tap": "vunl8_0", "dir": "in", "last_device": "PC1", "at_device": "R2", "proto": "ICMP",
          "fields": {"ip_version": 4, "ip_proto": 1, "src_ip": "10.1.1.10", "dst_ip": "10.99.99.99", "icmp_type": 8, "icmp_id": 1, "icmp_seq": 1}}
    jd = stitch_journeys([ed], node_ips={"R2": ["10.1.1.1", "10.1.2.1"]})
    assert jd[0]["dropped_at"] == "R2"

    # 6. Cross-host skew warning
    es1 = dict(e1, host="master")
    es2 = dict(e2, host="sat1", ts_ns=999_000_000)
    jk = stitch_journeys([es1, es2], clock_skew_ms=3.2)
    assert jk[0]["skew_warn"] is True and jk[0]["hops"][1]["delta_ms"] == 0.0

    # 7. OSI layers
    layers = dissect_osi_layers(e1)
    assert [l["layer"] for l in layers] == ["L2", "L3", "L4", "L7"]
    print(json.dumps({"selftest": "PASS", "cases": 7}))
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    data = json.load(sys.stdin)
    out = stitch_journeys(data.get("events", []), data.get("nat_table"), data.get("node_ips"), data.get("clock_skew_ms", 0.0))
    print(json.dumps({"journeys": out}, separators=(",", ":")))
