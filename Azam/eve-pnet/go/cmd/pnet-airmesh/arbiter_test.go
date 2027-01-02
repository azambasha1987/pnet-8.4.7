package main

import (
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"

	"eve-pnet/internal/snoop"
	"eve-pnet/internal/wirelessctl"
)

func buildTestHWSIM(signalDBm int32, frame []byte) string {
	framePad := (len(frame) + 3) &^ 3
	total := hwsimHdrLen + 8 + 4 + framePad
	msg := make([]byte, total)
	binary.LittleEndian.PutUint32(msg[0:4], uint32(total))
	// Attr 1: HWSIM_ATTR_SIGNAL (size=8, type=6, int32 dBm)
	off := hwsimHdrLen
	binary.LittleEndian.PutUint16(msg[off:off+2], 8)
	binary.LittleEndian.PutUint16(msg[off+2:off+4], hwsimAttrSignal)
	binary.LittleEndian.PutUint32(msg[off+4:off+8], uint32(signalDBm))
	// Attr 2: HWSIM_ATTR_FRAME (size=4+len(frame), type=3)
	off += 8
	binary.LittleEndian.PutUint16(msg[off:off+2], uint16(4+len(frame)))
	binary.LittleEndian.PutUint16(msg[off+2:off+4], hwsimAttrFrame)
	copy(msg[off+4:], frame)
	return base64.StdEncoding.EncodeToString(msg)
}

func TestArbiterDiscoveryAndSignalPatching(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("unix socket test runs on POSIX/Linux (and dry-compiled on Windows)")
	}
	tmp := t.TempDir()
	sessDir := filepath.Join(tmp, "1")
	apDir := filepath.Join(sessDir, "15")
	staDir := filepath.Join(sessDir, "17")
	_ = os.MkdirAll(apDir, 0o755)
	_ = os.MkdirAll(staDir, 0o755)

	// Opt-in RF marker + fresh canvas positions (~200 px apart => ~-60..-75 dBm).
	_ = os.WriteFile(filepath.Join(sessDir, "airduct-rf"), []byte("1\n"), 0o644)
	_ = os.WriteFile(filepath.Join(sessDir, "airduct-pos.json"), []byte(`{"15":[100,100],"17":[300,100]}`), 0o644)

	apLn, err := net.Listen("unix", filepath.Join(apDir, "airduct.sock"))
	if err != nil {
		t.Fatalf("listen ap: %v", err)
	}
	defer apLn.Close()
	staLn, err := net.Listen("unix", filepath.Join(staDir, "airduct.control.sock"))
	if err != nil {
		t.Fatalf("listen sta: %v", err)
	}
	defer staLn.Close()

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	ws := wirelessctl.NewStore(tmp, snoop.NewStore())
	cfg := arbiterConfig{
		RunGlob:    filepath.Join(tmp, "*", "*", "airduct.sock"),
		PosDir:     tmp,
		GuardName:  "",
		RFTier:     1,
		PingMode:   "string",
		CaptureMax: 1 << 20,
	}
	go func() { _ = runArbiter(ctx, cfg, ws) }()

	apConn, err := apLn.Accept()
	if err != nil {
		t.Fatalf("accept ap: %v", err)
	}
	defer apConn.Close()
	staConn, err := staLn.Accept()
	if err != nil {
		t.Fatalf("accept sta: %v", err)
	}
	defer staConn.Close()

	// STA sends ping (must receive bare "success") and macRequest.
	_ = WriteUvarintFrame(staConn, map[string]any{"jsonrpc": "2.0", "id": 1, "method": "ping"})
	b, err := ReadUvarintFrame(staConn)
	if err != nil {
		t.Fatalf("sta ping read: %v", err)
	}
	var pingResp map[string]any
	_ = json.Unmarshal(b, &pingResp)
	if pingResp["result"] != "success" {
		t.Fatalf("expected bare 'success' ping reply, got %s", string(b))
	}

	_ = WriteUvarintFrame(staConn, map[string]any{"jsonrpc": "2.0", "id": 2, "method": "macRequest", "params": map[string]int{"count": 2}})
	b, err = ReadUvarintFrame(staConn)
	if err != nil {
		t.Fatalf("sta mac read: %v", err)
	}
	if len(b) == 0 {
		t.Fatal("empty macRequest reply")
	}

	// AP sends sendFrame carrying hwsim signal -50 dBm; STA must receive patched injectFrame.
	_ = apConn.SetDeadline(time.Now().Add(3 * time.Second))
	_ = staConn.SetDeadline(time.Now().Add(3 * time.Second))
	rawB64 := buildTestHWSIM(-50, []byte{0x80, 0x00, 0x00, 0x00, 0xff, 0xff})
	_ = WriteUvarintFrame(apConn, map[string]any{"jsonrpc": "2.0", "id": 3, "method": "sendFrame", "params": rawB64})
	_, _ = ReadUvarintFrame(apConn) // ack

	gotRaw, err := ReadUvarintFrame(staConn)
	if err != nil {
		t.Fatalf("sta injectFrame read: %v", err)
	}
	var inj struct {
		Method string `json:"method"`
		Params string `json:"params"`
	}
	_ = json.Unmarshal(gotRaw, &inj)
	if inj.Method != "injectFrame" {
		t.Fatalf("expected injectFrame, got %s", string(gotRaw))
	}
	dec, _ := base64.StdEncoding.DecodeString(inj.Params)
	off, ok := hwsimSignalOffset(dec)
	if !ok {
		t.Fatal("missing hwsim signal attr in forwarded frame")
	}
	patchedSig := int32(binary.LittleEndian.Uint32(dec[off : off+4]))
	if patchedSig == -50 {
		t.Fatalf("expected signal patched by RF path-loss model, still -50 dBm")
	}
}

func TestRangeDeauthToDSAndCapture(t *testing.T) {
	tmp := t.TempDir()
	sess := "42"
	sessDir := filepath.Join(tmp, sess)
	if err := os.MkdirAll(sessDir, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(sessDir, "wifi-capture"), []byte("1"), 0o644)

	ws := wirelessctl.NewStore(tmp, snoop.NewStore())
	arb := newArbiter(arbiterConfig{PosDir: tmp, RFTier: 1, CaptureMax: 1 << 20}, ws, nil)

	apMAC := []byte{0x02, 0xb4, 0xe7, 0x40, 0x02, 0x0f}
	staMAC := []byte{0x00, 0x11, 0x22, 0x33, 0x44, 0x55}
	gwMAC := []byte{0x00, 0x1e, 0xf6, 0x9c, 0xf6, 0xff}

	// Register AP ownership via Beacon (type=0, subtype=8, addr3=apMAC).
	beacon := make([]byte, 36)
	beacon[0] = 0x80
	copy(beacon[4:10], []byte{0xff, 0xff, 0xff, 0xff, 0xff, 0xff})
	copy(beacon[10:16], apMAC)
	copy(beacon[16:22], apMAC)
	rawBeacon, _ := base64.StdEncoding.DecodeString(buildTestHWSIM(-50, beacon))
	if _, _, ok := arb.deauth.observeAndCheck(sess, "143", rawBeacon, beacon, func(string) (float64, bool) { return -120, true }, -85); ok {
		t.Fatal("beacon must not trigger deauth")
	}

	// FromDS=1 (AP->STA) data frame must NOT trigger deauth.
	fromDS := make([]byte, 28)
	fromDS[0] = 0x08 // Data
	fromDS[1] = 0x02 // FromDS=1
	copy(fromDS[4:10], staMAC)
	copy(fromDS[10:16], apMAC)
	copy(fromDS[16:22], gwMAC)
	rawFromDS, _ := base64.StdEncoding.DecodeString(buildTestHWSIM(-50, fromDS))
	if _, _, ok := arb.deauth.observeAndCheck(sess, "143", rawFromDS, fromDS, func(string) (float64, bool) { return -120, true }, -85); ok {
		t.Fatal("FromDS data frame must not trigger deauth")
	}

	// ToDS=1 (STA->AP) data frame where addr1=apMAC and addr3=gwMAC (not BSSID!)
	// must NOT trigger while in range (-60 dBm >= -85 dBm).
	toDS := make([]byte, 28)
	toDS[0] = 0x08 // Data
	toDS[1] = 0x01 // ToDS=1
	copy(toDS[4:10], apMAC)
	copy(toDS[10:16], staMAC)
	copy(toDS[16:22], gwMAC)
	rawToDS, _ := base64.StdEncoding.DecodeString(buildTestHWSIM(-50, toDS))
	if _, _, ok := arb.deauth.observeAndCheck(sess, "144", rawToDS, toDS, func(ap string) (float64, bool) {
		if ap != "143" {
			t.Fatalf("expected resolved AP 143, got %s", ap)
		}
		return -60, true
	}, -85); ok {
		t.Fatal("in-range ToDS data frame must not trigger deauth")
	}

	// Out-of-range ToDS=1 data frame must forge Deauth reason=7 with DA=sta, SA=ap, BSSID=ap.
	_, deauthFrame, ok := arb.deauth.observeAndCheck(sess, "144", rawToDS, toDS, func(ap string) (float64, bool) {
		if ap != "143" {
			t.Fatalf("expected resolved AP 143, got %s", ap)
		}
		return -120, true
	}, -85)
	if !ok {
		t.Fatal("expected forged deauth for out-of-range ToDS data frame")
	}
	if deauthFrame[0] != 0xc0 || binary.LittleEndian.Uint16(deauthFrame[24:26]) != 7 {
		t.Fatalf("unexpected deauth header/reason: %x", deauthFrame)
	}
	if string(deauthFrame[4:10]) != string(staMAC) || string(deauthFrame[10:16]) != string(apMAC) || string(deauthFrame[16:22]) != string(apMAC) {
		t.Fatalf("wrong deauth addresses: dst=%x src=%x bssid=%x", deauthFrame[4:10], deauthFrame[10:16], deauthFrame[16:22])
	}

	// Confirm captureFrame persists forged Deauth into wifi-capture.pcap (DLT_IEEE802_11=105).
	arb.captureFrame(sess, deauthFrame)
	arb.mu.Lock()
	if cf := arb.caps[sess]; cf != nil {
		_ = cf.f.Close()
		delete(arb.caps, sess)
	}
	arb.mu.Unlock()
	pcapBytes, err := os.ReadFile(filepath.Join(sessDir, "wifi-capture.pcap"))
	if err != nil {
		t.Fatalf("read pcap: %v", err)
	}
	if len(pcapBytes) != 24+16+len(deauthFrame) {
		t.Fatalf("unexpected pcap size: %d", len(pcapBytes))
	}
	if got := binary.LittleEndian.Uint32(pcapBytes[20:24]); got != dltIEEE80211 {
		t.Fatalf("unexpected linktype: %d", got)
	}
	if pcapBytes[24+16] != 0xc0 || binary.LittleEndian.Uint16(pcapBytes[24+16+24:24+16+26]) != 7 {
		t.Fatalf("captured frame is not Deauth reason=7")
	}
}

func TestRangeDeauthPruneSessions(t *testing.T) {
	rd := newRangeDeauthState()
	apMAC := []byte{0x02, 0xb4, 0xe7, 0x40, 0x02, 0x0f}
	beacon := make([]byte, 36)
	beacon[0] = 0x80
	copy(beacon[4:10], []byte{0xff, 0xff, 0xff, 0xff, 0xff, 0xff})
	copy(beacon[10:16], apMAC)
	copy(beacon[16:22], apMAC)
	rawBeacon, _ := base64.StdEncoding.DecodeString(buildTestHWSIM(-50, beacon))

	rd.observeAndCheck("1", "10", rawBeacon, beacon, func(string) (float64, bool) { return -50, true }, -85)
	rd.observeAndCheck("2", "20", rawBeacon, beacon, func(string) (float64, bool) { return -50, true }, -85)

	rd.pruneSessions(map[string]bool{"2": true})

	rd.mu.Lock()
	_, has1 := rd.bssidAP["1"]
	_, hasLast1 := rd.lastSent["1"]
	_, has2 := rd.bssidAP["2"]
	rd.mu.Unlock()
	if has1 || hasLast1 || !has2 {
		t.Fatalf("pruneSessions unexpected state: has1=%v hasLast1=%v has2=%v", has1, hasLast1, has2)
	}
}
