package snoop

import (
	"encoding/binary"
	"testing"
)

func TestObserveEthernetARPAnd80211Data(t *testing.T) {
	s := NewStore()
	// Minimal Ethernet ARP reply from 02:11:22:33:44:55 / 192.168.10.5
	arp := make([]byte, 42)
	copy(arp[6:12], []byte{0x02, 0x11, 0x22, 0x33, 0x44, 0x55})
	binary.BigEndian.PutUint16(arp[12:14], 0x0806)
	copy(arp[14+8:14+14], []byte{0x02, 0x11, 0x22, 0x33, 0x44, 0x55})
	copy(arp[14+14:14+18], []byte{192, 168, 10, 5})
	s.ObserveEthernet("1", "1", "e0", arp)

	// Minimal 802.11 Data (ToDS=1, FromDS=0) carrying LLC/SNAP IPv4 src=10.50.0.9
	dot11 := make([]byte, 24+8+20)
	binary.LittleEndian.PutUint16(dot11[0:2], 0x0108) // Data + ToDS
	copy(dot11[10:16], []byte{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0x01})
	copy(dot11[24:32], []byte{0xaa, 0xaa, 0x03, 0x00, 0x00, 0x00, 0x08, 0x00})
	dot11[32] = 0x45
	copy(dot11[32+12:32+16], []byte{10, 50, 0, 9})
	s.Observe80211Data("1", "9", dot11)

	got := s.List("1")
	if len(got) != 2 {
		t.Fatalf("expected 2 entries (wired ARP + wireless 802.11 IP), got %+v", got)
	}
	foundWiFi := false
	for _, e := range got {
		if e.MAC == "aa:bb:cc:dd:ee:01" && len(e.IPv4) == 1 && e.IPv4[0] == "10.50.0.9" {
			foundWiFi = true
		}
	}
	if !foundWiFi {
		t.Fatalf("missing wireless snooped IP: %+v", got)
	}
}
