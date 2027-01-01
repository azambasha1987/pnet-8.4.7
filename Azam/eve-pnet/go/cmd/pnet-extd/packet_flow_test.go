package main

import (
	"encoding/binary"
	"net"
	"os"
	"path/filepath"
	"testing"

	"eve-pnet/internal/auth"
)

func TestParseChronyTracking(t *testing.T) {
	sample := `Reference ID    : B97DBE7A (ntp-nts-2.ps5.canonical.com)
System time     : 0.001962875 seconds fast of NTP time
Last offset     : +0.000440123 seconds
RMS offset      : 0.003065726 seconds`
	off, rms := parseChronyTracking(sample)
	if off == nil || *off < 1.9 || *off > 2.0 {
		t.Fatalf("unexpected fast offset: %v", off)
	}
	if rms == nil || *rms < 3.0 || *rms > 3.1 {
		t.Fatalf("unexpected rms: %v", rms)
	}
	slow := "System time     : 0.000500000 seconds slow of NTP time\n"
	off2, rms2 := parseChronyTracking(slow)
	if off2 == nil || *off2 > -0.49 || *off2 < -0.51 {
		t.Fatalf("unexpected slow offset: %v", off2)
	}
	if rms2 != nil {
		t.Fatalf("expected nil rms, got %v", rms2)
	}
}

func TestResolveWatchIDAllowedAndAutoDetect(t *testing.T) {
	admin := &auth.UserInfo{Username: "admin", Role: "admin", Pod: 44}
	if _, err := resolveWatchIDAllowed(admin, nil, "44_2"); err != nil {
		t.Fatalf("admin should be allowed valid watch_id: %v", err)
	}
	if _, err := resolveWatchIDAllowed(admin, nil, "../etc/passwd"); err == nil {
		t.Fatalf("expected path traversal rejection")
	}
	user := &auth.UserInfo{Username: "bob", Role: "user", Pod: 5}
	sess := &auth.LabSession{Session: 12}
	if _, err := resolveWatchIDAllowed(user, sess, "5_12"); err != nil {
		t.Fatalf("owner should be allowed: %v", err)
	}
	if _, err := resolveWatchIDAllowed(user, sess, "9_99"); err == nil {
		t.Fatalf("cross-user watch_id must be rejected")
	}
	// Auto-detect
	dir := t.TempDir()
	_ = os.WriteFile(filepath.Join(dir, "5_12.json"), []byte("{}"), 0o644)
	_ = os.WriteFile(filepath.Join(dir, "9_99.json"), []byte("{}"), 0o644)
	if got := autoDetectWatchID(dir, user, sess); got != "5_12" {
		t.Fatalf("expected 5_12, got %q", got)
	}
	if got := autoDetectWatchID(dir, admin, &auth.LabSession{Session: 99}); got != "9_99" {
		t.Fatalf("admin session 99 expected 9_99, got %q", got)
	}
}

func TestDecodeWirePacketICMPAndARP(t *testing.T) {
	// VLAN 10 IPv4 ICMP echo request
	pkt := make([]byte, 18+20+12)
	copy(pkt[0:6], []byte{0, 1, 2, 3, 4, 5})
	copy(pkt[6:12], []byte{6, 7, 8, 9, 10, 11})
	binary.BigEndian.PutUint16(pkt[12:14], 0x8100)
	binary.BigEndian.PutUint16(pkt[14:16], 10)
	binary.BigEndian.PutUint16(pkt[16:18], 0x0800)
	pkt[18] = 0x45
	pkt[19] = 0xB8 // DSCP EF
	binary.BigEndian.PutUint16(pkt[22:24], 0x1234)
	binary.BigEndian.PutUint16(pkt[24:26], 0x4000) // DF
	pkt[26] = 64
	pkt[27] = 1
	copy(pkt[30:34], net.ParseIP("10.99.1.1").To4())
	copy(pkt[34:38], net.ParseIP("10.99.1.2").To4())
	pkt[38] = 8
	binary.BigEndian.PutUint16(pkt[42:44], 42)
	binary.BigEndian.PutUint16(pkt[44:46], 7)
	copy(pkt[46:50], []byte("TEST"))
	dec := decodeWirePacket(pkt, 98, 0)
	if dec.Proto != "ICMP" || dec.Kind != "echo request" || dec.VLAN != "10" {
		t.Fatalf("unexpected icmp decode: %+v", dec)
	}
	if dec.Fields["ttl"] != 64 || dec.Fields["dscp"] != "EF" || dec.Fields["ip_id"] != 0x1234 || dec.Fields["icmp_seq"] != 7 {
		t.Fatalf("unexpected icmp fields: %+v", dec.Fields)
	}
	// ARP request
	arp := make([]byte, 42)
	binary.BigEndian.PutUint16(arp[12:14], 0x0806)
	binary.BigEndian.PutUint16(arp[14:16], 1)
	binary.BigEndian.PutUint16(arp[16:18], 0x0800)
	arp[18], arp[19] = 6, 4
	binary.BigEndian.PutUint16(arp[20:22], 1)
	copy(arp[28:32], net.ParseIP("10.99.1.1").To4())
	copy(arp[38:42], net.ParseIP("10.99.1.2").To4())
	da := decodeWirePacket(arp, 42, 0)
	if da.Proto != "ARP" || da.Kind != "request" || da.Fields["arp_tpa"] != "10.99.1.2" {
		t.Fatalf("unexpected arp decode: %+v", da)
	}
}

func TestSafeWatchPathAndReadEvents(t *testing.T) {
	dir := t.TempDir()
	p, err := safeWatchPath(dir, "1_12", ".events.json")
	if err != nil {
		t.Fatalf("safeWatchPath failed: %v", err)
	}
	data := map[string]any{
		"watch_id":    "1_12",
		"active":      true,
		"event_count": 3,
		"events": []map[string]any{
			{"seq": 0, "proto": "ARP"},
			{"seq": 1, "proto": "ICMP"},
			{"seq": 2, "proto": "TCP"},
		},
	}
	if err := atomicWriteJSONFile(p, data, 0o644); err != nil {
		t.Fatalf("atomicWriteJSONFile failed: %v", err)
	}
	res, err := readWatchEventsJSON(p, 0)
	if err != nil {
		t.Fatalf("readWatchEventsJSON failed: %v", err)
	}
	evs, _ := res["events"].([]any)
	if len(evs) != 2 {
		t.Fatalf("expected 2 incremental events (>0), got %d", len(evs))
	}
	link := filepath.Join(dir, "2_99.events.json")
	if err := os.Symlink(p, link); err == nil {
		if _, err := safeWatchPath(dir, "2_99", ".events.json"); err == nil {
			t.Fatalf("symlink must be rejected")
		}
	}
}

func TestBuildPCAPBytes(t *testing.T) {
	evs := []watchRecEvent{
		{Seq: 0, TsNs: 1798708036173681000, raw: make([]byte, 42), wirelen: 42},
		{Seq: 1, TsNs: 1798708036173781000, raw: make([]byte, 98), wirelen: 98},
	}
	all := buildPCAPBytes(evs, nil)
	if len(all) != 24+16+42+16+98 {
		t.Fatalf("unexpected pcap length: %d", len(all))
	}
	if all[0] != 0xd4 || all[1] != 0xc3 || all[2] != 0xb2 || all[3] != 0xa1 {
		t.Fatalf("bad pcap magic: %x", all[:4])
	}
	one := buildPCAPBytes(evs, map[int]bool{1: true})
	if len(one) != 24+16+98 {
		t.Fatalf("unexpected filtered pcap length: %d", len(one))
	}
}

func TestBuildCombinedBPFRejectsFlagsAndErrors(t *testing.T) {
	emptyConf := watchConfFile{}
	bpf, err := buildCombinedBPF(emptyConf)
	if err != nil || bpf != nil {
		t.Fatalf("empty filters should return nil,nil; got bpf=%v err=%v", bpf, err)
	}
	badConf := watchConfFile{
		Filters: []struct {
			ID   string `json:"id"`
			Expr string `json:"expr"`
		}{{ID: "f1", Expr: "-z/tmp/pwn.sh"}},
	}
	if _, err := buildCombinedBPF(badConf); err == nil {
		t.Fatal("expected CLI flag inside filter expression to be rejected with error (no silent nil fallback)")
	}
}
