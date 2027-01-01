package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestShadowCheckAndMACUniqueness(t *testing.T) {
	fxDir := filepath.Join("..", "..", "..", "overlays", "airduct-fixtures")
	if err := RunShadowCheck(fxDir); err != nil {
		t.Fatalf("RunShadowCheck(%s) failed: %v", fxDir, err)
	}

	// Negative test: mismatch must fail closed.
	tmp := t.TempDir()
	bad, _ := json.Marshal(ShadowFixture{
		PortKind: "control", HostID: 0, Session: 1, Node: 1,
		Calls: []ShadowCallCheck{{Request: RPCMessage{JSONRPC: "2.0", ID: json.RawMessage("1"), Method: "ping"}, ExpectSubstr: "BOGUS_EXPECTED"}},
	})
	_ = os.WriteFile(filepath.Join(tmp, "bad.json"), bad, 0o600)
	if err := RunShadowCheck(tmp); err == nil {
		t.Fatal("expected mismatched shadow fixture to fail closed")
	}

	// MAC blocks across Master (host 0) and Satellite (host 1) must never collide.
	m := AllocMACBlock(0, 10, 1, 2)
	s := AllocMACBlock(1, 10, 1, 2)
	if m[0] == s[0] || m[1] == s[1] {
		t.Fatalf("MAC collision across hosts: master=%v sat=%v", m, s)
	}

	// Relay packet encode/decode round-trip.
	raw := EncodeRelayPacket(42, 7, 37, 200, 1, []byte("dot11frame"))
	sid, src, ch, tx, fl, pay, err := DecodeRelayPacket(raw)
	if err != nil || sid != 42 || src != 7 || ch != 37 || tx != 200 || fl != 1 || !bytes.Equal(pay, []byte("dot11frame")) {
		t.Fatalf("relay round trip failed: %d %d %d %d %d %q %v", sid, src, ch, tx, fl, pay, err)
	}
}
