package snoop

import (
	"encoding/binary"
	"net/netip"
	"strings"
	"sync"
	"time"
)

// Entry records a passively snooped MAC -> IP association (wired OR wireless Data frames).
type Entry struct {
	SessionID string   `json:"session_id"`
	NodeID    string   `json:"node_id,omitempty"`
	Iface     string   `json:"iface,omitempty"`
	MAC       string   `json:"mac"`
	IPv4      []string `json:"ipv4,omitempty"`
	IPv6      []string `json:"ipv6,omitempty"`
	Source    string   `json:"source"` // arp | dhcpv4 | ndp | ipv4 | ipv6
	UpdatedAt int64    `json:"updated_at"`
}

// Store maintains passive L3 address discoveries per session (beats CML 2.11's no-wireless-IP gap!).
type Store struct {
	mu      sync.RWMutex
	entries map[string]map[string]*Entry // session -> mac -> Entry
}

// NewStore creates a new L3 snooper table.
func NewStore() *Store {
	return &Store{entries: make(map[string]map[string]*Entry)}
}

func fmtMAC(b []byte) string {
	const hexChars = "0123456789abcdef"
	var out [17]byte
	for i := 0; i < 6; i++ {
		if i > 0 {
			out[i*3-1] = ':'
		}
		out[i*3] = hexChars[b[i]>>4]
		out[i*3+1] = hexChars[b[i]&0x0f]
	}
	return string(out[:])
}

// ObserveEthernet inspects a raw Ethernet II frame (handling optional 802.1Q tag)
// and extracts ARP / IPv4 / IPv6 sender mappings.
func (s *Store) ObserveEthernet(sessionID, nodeID, iface string, frame []byte) {
	if len(frame) < 14 {
		return
	}
	srcMAC := fmtMAC(frame[6:12])
	ethType := binary.BigEndian.Uint16(frame[12:14])
	off := 14
	if ethType == 0x8100 || ethType == 0x88a8 {
		if len(frame) < 18 {
			return
		}
		ethType = binary.BigEndian.Uint16(frame[16:18])
		off = 18
	}
	switch ethType {
	case 0x0806: // ARP
		if len(frame) >= off+28 {
			senderIP, ok := netip.AddrFromSlice(frame[off+14 : off+18])
			if ok && !senderIP.IsUnspecified() {
				s.Record(sessionID, nodeID, iface, fmtMAC(frame[off+8:off+14]), senderIP.String(), "arp")
			}
		}
	case 0x0800: // IPv4 (check DHCPv4 BOOTREPLY yiaddr if UDP 67->68, else src IP)
		if len(frame) >= off+20 {
			ihl := int(frame[off]&0x0f) * 4
			if ihl >= 20 && len(frame) >= off+ihl {
				if frame[off+9] == 17 && len(frame) >= off+ihl+8+240 {
					srcPort := binary.BigEndian.Uint16(frame[off+ihl : off+ihl+2])
					dstPort := binary.BigEndian.Uint16(frame[off+ihl+2 : off+ihl+4])
					if srcPort == 67 && dstPort == 68 {
						bootp := frame[off+ihl+8:]
						yiaddr, ok := netip.AddrFromSlice(bootp[16:20])
						chaddr := fmtMAC(bootp[28:34])
						if ok && !yiaddr.IsUnspecified() {
							s.Record(sessionID, nodeID, iface, chaddr, yiaddr.String(), "dhcpv4")
							return
						}
					}
				}
				srcIP, ok := netip.AddrFromSlice(frame[off+12 : off+16])
				if ok && !srcIP.IsUnspecified() {
					s.Record(sessionID, nodeID, iface, srcMAC, srcIP.String(), "ipv4")
				}
			}
		}
	case 0x86dd: // IPv6
		if len(frame) >= off+40 {
			srcIP, ok := netip.AddrFromSlice(frame[off+8 : off+24])
			if ok && !srcIP.IsUnspecified() {
				s.Record(sessionID, nodeID, iface, srcMAC, srcIP.String(), "ipv6")
			}
		}
	}
}

// Observe80211Data inspects an unencrypted IEEE 802.11 Data frame with LLC/SNAP header (AA AA 03 00 00 00)
// and feeds the inner ethertype payload directly to the same ARP/DHCPv4/IPv6 extractor.
func (s *Store) Observe80211Data(sessionID, nodeID string, frame []byte) {
	if len(frame) < 32 {
		return
	}
	fc := binary.LittleEndian.Uint16(frame[0:2])
	ftype := (fc >> 2) & 0x3
	if ftype != 2 { // Data frame only
		return
	}
	toDS := (fc>>8)&1 == 1
	fromDS := (fc>>9)&1 == 1
	hdrLen := 24
	if toDS && fromDS {
		hdrLen = 30
	}
	if (fc>>4)&0x8 != 0 { // QoS Data
		hdrLen += 2
	}
	if len(frame) < hdrLen+8 {
		return
	}
	llc := frame[hdrLen:]
	if llc[0] != 0xaa || llc[1] != 0xaa || llc[2] != 0x03 || llc[3] != 0x00 || llc[4] != 0x00 || llc[5] != 0x00 {
		return
	}
	var sa []byte
	if !fromDS {
		sa = frame[10:16]
	} else if !toDS {
		sa = frame[16:22]
	} else {
		sa = frame[24:30]
	}
	// Synthesize minimal Ethernet header so ObserveEthernet reuses one exact code path.
	synth := make([]byte, 14+len(llc)-8)
	copy(synth[6:12], sa)
	copy(synth[12:14], llc[6:8])
	copy(synth[14:], llc[8:])
	s.ObserveEthernet(sessionID, nodeID, "wlan0", synth)
}

// Record inserts or updates a snooped MAC->IP entry.
func (s *Store) Record(sessionID, nodeID, iface, mac, ip, source string) {
	mac = strings.ToLower(strings.TrimSpace(mac))
	ip = strings.TrimSpace(ip)
	if mac == "" || ip == "" {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	byMAC := s.entries[sessionID]
	if byMAC == nil {
		byMAC = make(map[string]*Entry)
		s.entries[sessionID] = byMAC
	}
	e := byMAC[mac]
	if e == nil {
		e = &Entry{SessionID: sessionID, MAC: mac}
		byMAC[mac] = e
	}
	if nodeID != "" {
		e.NodeID = nodeID
	}
	if iface != "" {
		e.Iface = iface
	}
	e.Source = source
	e.UpdatedAt = time.Now().Unix()
	if strings.Contains(ip, ":") {
		e.IPv6 = appendUnique(e.IPv6, ip)
	} else {
		e.IPv4 = appendUnique(e.IPv4, ip)
	}
}

func appendUnique(list []string, v string) []string {
	for _, x := range list {
		if x == v {
			return list
		}
	}
	if len(list) >= 8 {
		list = list[1:]
	}
	return append(list, v)
}

// List returns all snooped L3 entries for a session.
func (s *Store) List(sessionID string) []Entry {
	s.mu.RLock()
	defer s.mu.RUnlock()
	byMAC := s.entries[sessionID]
	out := make([]Entry, 0, len(byMAC))
	for _, e := range byMAC {
		cp := *e
		cp.IPv4 = append([]string(nil), e.IPv4...)
		cp.IPv6 = append([]string(nil), e.IPv6...)
		out = append(out, cp)
	}
	return out
}

// Clear deletes all snooped addresses for a session (or one node if nodeID != "").
func (s *Store) Clear(sessionID, nodeID string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if nodeID == "" {
		delete(s.entries, sessionID)
		return
	}
	for mac, e := range s.entries[sessionID] {
		if e.NodeID == nodeID {
			delete(s.entries[sessionID], mac)
		}
	}
}
