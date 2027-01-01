package main

import (
	"crypto/sha1"
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"net/netip"
	"strconv"
)

var dscpNames = map[byte]string{
	8: "CS1", 10: "AF11", 12: "AF12", 14: "AF13", 16: "CS2",
	18: "AF21", 20: "AF22", 22: "AF23", 24: "CS3", 26: "AF31",
	28: "AF32", 30: "AF33", 32: "CS4", 34: "AF41", 36: "AF42",
	38: "AF43", 40: "CS5", 46: "EF", 48: "CS6", 56: "CS7",
}

var protoNames = map[byte]string{
	1: "ICMP", 2: "IGMP", 4: "IP-in-IP", 6: "TCP", 17: "UDP", 41: "6in4",
	44: "IPv6-frag", 46: "RSVP", 47: "GRE", 50: "ESP", 51: "AH",
	58: "ICMPv6", 88: "EIGRP", 89: "OSPF", 103: "PIM", 112: "VRRP",
	115: "L2TPv3", 124: "IS-IS", 132: "SCTP",
}

var portNames = map[uint16]string{
	20: "FTP", 21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 49: "TACACS+",
	53: "DNS", 67: "DHCP", 68: "DHCP", 69: "TFTP", 80: "HTTP", 123: "NTP",
	161: "SNMP", 162: "SNMP", 179: "BGP", 389: "LDAP", 443: "HTTPS", 445: "SMB",
	500: "IKE", 514: "Syslog", 520: "RIP", 521: "RIPng", 546: "DHCPv6",
	547: "DHCPv6", 646: "LDP", 830: "NETCONF", 1812: "RADIUS", 1813: "RADIUS",
	1985: "HSRP", 3784: "BFD", 4500: "NAT-T", 4789: "VXLAN", 5060: "SIP",
	5353: "mDNS", 8472: "VXLAN",
}

var icmpKinds = map[byte]string{
	0: "echo reply", 3: "unreachable", 5: "redirect", 8: "echo request",
	11: "time exceeded", 13: "timestamp", 14: "timestamp reply",
}

var icmp6Kinds = map[byte]string{
	1: "unreachable", 2: "too big", 3: "time exceeded", 128: "echo request",
	129: "echo reply", 133: "RS", 134: "RA", 135: "NS", 136: "NA",
}

var ospfKinds = map[byte]string{1: "Hello", 2: "DBD", 3: "LSR", 4: "LSU", 5: "LSAck"}
var eigrpKinds = map[byte]string{1: "Update", 2: "Request", 3: "Query", 4: "Reply", 5: "Hello", 10: "SIA-Query", 11: "SIA-Reply"}
var bgpKinds = map[byte]string{1: "OPEN", 2: "UPDATE", 3: "NOTIFICATION", 4: "KEEPALIVE", 5: "ROUTE-REFRESH"}
var dhcpKinds = map[byte]string{1: "Discover", 2: "Offer", 3: "Request", 4: "Decline", 5: "Ack", 6: "Nak", 7: "Release", 8: "Inform"}

type decodedPacket struct {
	Proto  string
	Kind   string
	Info   string
	VLAN   string
	SrcIP  string
	DstIP  string
	Fields map[string]any
}

func fmtMACBytes(b []byte) string {
	return fmt.Sprintf("%02x:%02x:%02x:%02x:%02x:%02x", b[0], b[1], b[2], b[3], b[4], b[5])
}

func payloadSHA1Prefix(pkt []byte, off int) string {
	if off < 0 || off >= len(pkt) {
		return ""
	}
	end := off + 64
	if end > len(pkt) {
		end = len(pkt)
	}
	if end <= off {
		return ""
	}
	sum := sha1.Sum(pkt[off:end])
	return hex.EncodeToString(sum[:])[:8]
}

func dscpLabel(v byte) string {
	if v == 0 {
		return ""
	}
	if nm, ok := dscpNames[v]; ok {
		return nm
	}
	return strconv.Itoa(int(v))
}

func decodeDHCPKind(pkt []byte, po int) string {
	if len(pkt) < po+240 {
		return ""
	}
	if pkt[po+236] != 0x63 || pkt[po+237] != 0x82 || pkt[po+238] != 0x53 || pkt[po+239] != 0x63 {
		return ""
	}
	i := po + 240
	for i+1 < len(pkt) {
		c := pkt[i]
		if c == 0 {
			i++
			continue
		}
		if c == 255 {
			break
		}
		ln := int(pkt[i+1])
		if c == 53 && ln >= 1 && i+2 < len(pkt) {
			return dhcpKinds[pkt[i+2]]
		}
		i += 2 + ln
	}
	return ""
}

func decodeL4(fields map[string]any, proto byte, pkt []byte, lo int) (name, spTxt, dpTxt, kind string) {
	name = protoNames[proto]
	if name == "" {
		name = fmt.Sprintf("proto %d", proto)
	}
	spTxt, dpTxt = " > ", ""
	n := len(pkt)
	switch proto {
	case 6: // TCP
		if n >= lo+20 {
			sp := binary.BigEndian.Uint16(pkt[lo : lo+2])
			dp := binary.BigEndian.Uint16(pkt[lo+2 : lo+4])
			seq := binary.BigEndian.Uint32(pkt[lo+4 : lo+8])
			ack := binary.BigEndian.Uint32(pkt[lo+8 : lo+12])
			doff := int(pkt[lo+12]>>4) * 4
			if doff < 20 {
				doff = 20
			}
			fl := pkt[lo+13]
			win := binary.BigEndian.Uint16(pkt[lo+14 : lo+16])
			fields["sport"] = int(sp)
			fields["dport"] = int(dp)
			fields["tcp_seq"] = seq
			fields["tcp_ack"] = ack
			fields["tcp_flags"] = fmt.Sprintf("0x%02x", fl)
			fields["tcp_win"] = int(win)
			if h := payloadSHA1Prefix(pkt, lo+doff); h != "" {
				fields["payload_sha1_8"] = h
			}
			svc := ""
			if nm, ok := portNames[sp]; ok {
				svc = nm
			}
			if nm, ok := portNames[dp]; ok && (svc == "" || dp < sp) {
				svc = nm
			}
			if svc != "" {
				name = svc
			}
			switch {
			case fl&0x04 != 0:
				kind = "RST"
			case fl&0x02 != 0 && fl&0x10 != 0:
				kind = "SYN-ACK"
			case fl&0x02 != 0:
				kind = "SYN"
			case fl&0x01 != 0:
				kind = "FIN"
			case svc == "BGP" && n >= lo+doff+19:
				isMarker := true
				for k := 0; k < 16; k++ {
					if pkt[lo+doff+k] != 0xff {
						isMarker = false
						break
					}
				}
				if isMarker {
					kind = bgpKinds[pkt[lo+doff+18]]
				}
			}
			spTxt = fmt.Sprintf(":%d > ", sp)
			dpTxt = fmt.Sprintf(":%d", dp)
		}
	case 17: // UDP
		if n >= lo+8 {
			sp := binary.BigEndian.Uint16(pkt[lo : lo+2])
			dp := binary.BigEndian.Uint16(pkt[lo+2 : lo+4])
			fields["sport"] = int(sp)
			fields["dport"] = int(dp)
			if h := payloadSHA1Prefix(pkt, lo+8); h != "" {
				fields["payload_sha1_8"] = h
			}
			svc := ""
			if nm, ok := portNames[sp]; ok {
				svc = nm
			}
			if nm, ok := portNames[dp]; ok && (svc == "" || dp < sp) {
				svc = nm
			}
			if svc != "" {
				name = svc
			}
			switch svc {
			case "DNS", "mDNS":
				if n > lo+10 {
					if pkt[lo+10]&0x80 != 0 {
						kind = "response"
					} else {
						kind = "query"
					}
				}
			case "DHCP":
				kind = decodeDHCPKind(pkt, lo+8)
			case "VXLAN":
				if n >= lo+16 && pkt[lo+8]&0x08 != 0 {
					vni := binary.BigEndian.Uint32(pkt[lo+12:lo+16]) >> 8
					fields["vni"] = vni
					kind = fmt.Sprintf("VNI %d", vni)
				}
			}
			spTxt = fmt.Sprintf(":%d > ", sp)
			dpTxt = fmt.Sprintf(":%d", dp)
		}
	case 1: // ICMP
		if n >= lo+4 {
			it, ic := pkt[lo], pkt[lo+1]
			fields["icmp_type"] = int(it)
			fields["icmp_code"] = int(ic)
			kind = icmpKinds[it]
			if (it == 0 || it == 8 || it == 13 || it == 14) && n >= lo+8 {
				fields["icmp_id"] = int(binary.BigEndian.Uint16(pkt[lo+4 : lo+6]))
				fields["icmp_seq"] = int(binary.BigEndian.Uint16(pkt[lo+6 : lo+8]))
				if h := payloadSHA1Prefix(pkt, lo+8); h != "" {
					fields["payload_sha1_8"] = h
				}
			} else if h := payloadSHA1Prefix(pkt, lo+4); h != "" {
				fields["payload_sha1_8"] = h
			}
		}
	case 58: // ICMPv6
		if n >= lo+4 {
			it, ic := pkt[lo], pkt[lo+1]
			fields["icmp_type"] = int(it)
			fields["icmp_code"] = int(ic)
			kind = icmp6Kinds[it]
			if (it == 128 || it == 129) && n >= lo+8 {
				fields["icmp_id"] = int(binary.BigEndian.Uint16(pkt[lo+4 : lo+6]))
				fields["icmp_seq"] = int(binary.BigEndian.Uint16(pkt[lo+6 : lo+8]))
				if h := payloadSHA1Prefix(pkt, lo+8); h != "" {
					fields["payload_sha1_8"] = h
				}
			} else if h := payloadSHA1Prefix(pkt, lo+4); h != "" {
				fields["payload_sha1_8"] = h
			}
		}
	case 89: // OSPF
		if n > lo+1 {
			kind = ospfKinds[pkt[lo+1]]
		}
		if h := payloadSHA1Prefix(pkt, lo); h != "" {
			fields["payload_sha1_8"] = h
		}
	case 88: // EIGRP
		if n > lo+1 {
			kind = eigrpKinds[pkt[lo+1]]
			if kind == "Hello" && n >= lo+16 && binary.BigEndian.Uint32(pkt[lo+12:lo+16]) != 0 {
				kind = "Ack"
			}
		}
		if h := payloadSHA1Prefix(pkt, lo); h != "" {
			fields["payload_sha1_8"] = h
		}
	case 50: // ESP (encrypted)
		if n >= lo+8 {
			fields["esp_spi"] = fmt.Sprintf("0x%08x", binary.BigEndian.Uint32(pkt[lo:lo+4]))
			fields["esp_seq"] = binary.BigEndian.Uint32(pkt[lo+4 : lo+8])
			fields["encrypted"] = true
		}
	default:
		if h := payloadSHA1Prefix(pkt, lo); h != "" {
			fields["payload_sha1_8"] = h
		}
	}
	return name, spTxt, dpTxt, kind
}

// decodeWirePacket extracts both human-readable summary and correlation/diff fields.
func decodeWirePacket(pkt []byte, wirelen int, outerVLAN int) decodedPacket {
	fields := map[string]any{"wirelen": wirelen}
	res := decodedPacket{
		Proto:  "Ethernet",
		Info:   fmt.Sprintf("%dB", wirelen),
		Fields: fields,
	}
	n := len(pkt)
	if n < 14 {
		return res
	}
	fields["dst_mac"] = fmtMACBytes(pkt[0:6])
	fields["src_mac"] = fmtMACBytes(pkt[6:12])
	eth := binary.BigEndian.Uint16(pkt[12:14])
	off := 14
	var vids []int
	if outerVLAN > 0 {
		vids = append(vids, outerVLAN)
	}
	for (eth == 0x8100 || eth == 0x88A8 || eth == 0x9100) && n >= off+4 && len(vids) < 2 {
		v := int(binary.BigEndian.Uint16(pkt[off:off+2]) & 0x0FFF)
		if v > 0 {
			vids = append(vids, v)
		}
		eth = binary.BigEndian.Uint16(pkt[off+2 : off+4])
		off += 4
	}
	fields["eth_type"] = fmt.Sprintf("0x%04x", eth)
	tagPrefix := ""
	if len(vids) > 0 {
		fields["outer_vlan"] = vids[0]
		res.VLAN = strconv.Itoa(vids[0])
		if len(vids) > 1 {
			fields["inner_vlan"] = vids[1]
			res.VLAN = fmt.Sprintf("%d.%d", vids[0], vids[1])
		}
		tagPrefix = "vlan" + res.VLAN + " "
	}

	switch eth {
	case 0x0800: // IPv4
		if n < off+20 {
			return res
		}
		ihl := int(pkt[off]&0x0f) * 4
		if pkt[off]>>4 != 4 || ihl < 20 || n < off+ihl {
			return res
		}
		tos := pkt[off+1]
		ipID := int(binary.BigEndian.Uint16(pkt[off+4 : off+6]))
		ff := binary.BigEndian.Uint16(pkt[off+6 : off+8])
		ttl := int(pkt[off+8])
		proto := pkt[off+9]
		cksum := binary.BigEndian.Uint16(pkt[off+10 : off+12])
		src, _ := netip.AddrFromSlice(pkt[off+12 : off+16])
		dst, _ := netip.AddrFromSlice(pkt[off+16 : off+20])
		res.SrcIP = src.String()
		res.DstIP = dst.String()
		fields["ip_version"] = 4
		fields["ip_id"] = ipID
		fields["df"] = (ff & 0x4000) != 0
		fields["frag_off"] = int(ff & 0x1FFF)
		fields["ttl"] = ttl
		fields["ip_proto"] = int(proto)
		if dl := dscpLabel(tos >> 2); dl != "" {
			fields["dscp"] = dl
		}
		fields["ecn"] = int(tos & 0x03)
		fields["ip_cksum"] = fmt.Sprintf("0x%04x", cksum)
		fields["src_ip"] = res.SrcIP
		fields["dst_ip"] = res.DstIP
		name, sp, dp, kind := decodeL4(fields, proto, pkt, off+ihl)
		if (ff & 0x1FFF) != 0 {
			name = protoNames[proto]
			if name == "" {
				name = fmt.Sprintf("proto %d", proto)
			}
			sp, dp, kind = " > ", "", "frag"
		}
		res.Proto = name
		res.Kind = kind
		if kind != "" {
			res.Info = fmt.Sprintf("%s%s%s%s%s %s %s %dB", tagPrefix, res.SrcIP, sp, res.DstIP, dp, name, kind, wirelen)
		} else {
			res.Info = fmt.Sprintf("%s%s%s%s%s %s %dB", tagPrefix, res.SrcIP, sp, res.DstIP, dp, name, wirelen)
		}
		return res
	case 0x86DD: // IPv6
		if n < off+40 || pkt[off]>>4 != 6 {
			return res
		}
		tc := ((pkt[off] & 0x0F) << 4) | (pkt[off+1] >> 4)
		proto := pkt[off+6]
		ttl := int(pkt[off+7])
		src, _ := netip.AddrFromSlice(pkt[off+8 : off+24])
		dst, _ := netip.AddrFromSlice(pkt[off+24 : off+40])
		lo := off + 40
		frag := false
		for i := 0; i < 8; i++ {
			if (proto == 0 || proto == 43 || proto == 60) && n >= lo+2 {
				proto = pkt[lo]
				lo += (int(pkt[lo+1]) + 1) * 8
			} else if proto == 44 && n >= lo+8 {
				if binary.BigEndian.Uint16(pkt[lo+2:lo+4])&0xFFF8 != 0 {
					frag = true
					break
				}
				proto = pkt[lo]
				lo += 8
			} else if proto == 51 && n >= lo+2 {
				proto = pkt[lo]
				lo += (int(pkt[lo+1]) + 2) * 4
			} else {
				break
			}
			if lo >= n {
				break
			}
		}
		res.SrcIP = src.String()
		res.DstIP = dst.String()
		fields["ip_version"] = 6
		fields["ttl"] = ttl
		fields["ip_proto"] = int(proto)
		if dl := dscpLabel(tc >> 2); dl != "" {
			fields["dscp"] = dl
		}
		fields["ecn"] = int(tc & 0x03)
		fields["src_ip"] = res.SrcIP
		fields["dst_ip"] = res.DstIP
		name, sp, dp, kind := protoNames[proto], " > ", "", ""
		if !frag {
			name, sp, dp, kind = decodeL4(fields, proto, pkt, lo)
		} else if name == "" {
			name = "IPv6-frag"
		}
		res.Proto = name
		res.Kind = kind
		if kind != "" {
			res.Info = fmt.Sprintf("%s%s%s%s%s %s %s %dB", tagPrefix, res.SrcIP, sp, res.DstIP, dp, name, kind, wirelen)
		} else {
			res.Info = fmt.Sprintf("%s%s%s%s%s %s %dB", tagPrefix, res.SrcIP, sp, res.DstIP, dp, name, wirelen)
		}
		return res
	case 0x0806: // ARP
		res.Proto = "ARP"
		res.Info = tagPrefix + fmt.Sprintf("ARP %dB", wirelen)
		if n >= off+28 {
			op := binary.BigEndian.Uint16(pkt[off+6 : off+8])
			sha := fmtMACBytes(pkt[off+8 : off+14])
			spa, _ := netip.AddrFromSlice(pkt[off+14 : off+18])
			tha := fmtMACBytes(pkt[off+18 : off+24])
			tpa, _ := netip.AddrFromSlice(pkt[off+24 : off+28])
			fields["arp_op"] = int(op)
			fields["arp_sha"] = sha
			fields["arp_spa"] = spa.String()
			fields["arp_tha"] = tha
			fields["arp_tpa"] = tpa.String()
			if h := payloadSHA1Prefix(pkt, off); h != "" {
				fields["payload_sha1_8"] = h
			}
			switch op {
			case 1:
				res.Kind = "request"
				res.Info = fmt.Sprintf("%sWho has %s? Tell %s", tagPrefix, tpa, spa)
			case 2:
				res.Kind = "reply"
				res.Info = fmt.Sprintf("%s%s is at %s", tagPrefix, spa, sha)
			}
		}
		return res
	case 0x8847, 0x8848:
		res.Proto = "MPLS"
		if n >= off+4 {
			hdr := binary.BigEndian.Uint32(pkt[off : off+4])
			fields["mpls_label"] = hdr >> 12
			fields["mpls_ttl"] = int(hdr & 0xFF)
			res.Info = fmt.Sprintf("%sMPLS label %d %dB", tagPrefix, hdr>>12, wirelen)
		}
		return res
	case 0x88CC:
		res.Proto = "LLDP"
		res.Info = fmt.Sprintf("%sLLDP %dB", tagPrefix, wirelen)
		return res
	default:
		if eth < 0x0600 && n >= off+3 {
			dsap, ssap := pkt[off], pkt[off+1]
			if dsap == 0x42 && ssap == 0x42 {
				res.Proto = "STP"
				if n >= off+7 && pkt[off+5] == 2 {
					res.Proto = "RSTP"
				} else if n >= off+7 && pkt[off+5] == 3 {
					res.Proto = "MSTP"
				}
				res.Info = fmt.Sprintf("%s%s BPDU %dB", tagPrefix, res.Proto, wirelen)
				return res
			}
			if dsap == 0xFE && ssap == 0xFE {
				res.Proto = "IS-IS"
				res.Info = fmt.Sprintf("%sIS-IS %dB", tagPrefix, wirelen)
				return res
			}
			if dsap == 0xAA && ssap == 0xAA && n >= off+8 && pkt[off+3] == 0x00 && pkt[off+4] == 0x00 && pkt[off+5] == 0x0c {
				pid := binary.BigEndian.Uint16(pkt[off+6 : off+8])
				switch pid {
				case 0x2000:
					res.Proto = "CDP"
				case 0x010b:
					res.Proto = "PVST+"
				case 0x2003:
					res.Proto = "VTP"
				case 0x2004:
					res.Proto = "DTP"
				}
				res.Info = fmt.Sprintf("%s%s %dB", tagPrefix, res.Proto, wirelen)
				return res
			}
		}
		res.Info = fmt.Sprintf("%sEtherType 0x%04x %dB", tagPrefix, eth, wirelen)
		return res
	}
}
