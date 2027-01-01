package main

import (
	"context"
	"encoding/base64"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestLoadRelayEnvFile(t *testing.T) {
	p := filepath.Join(t.TempDir(), "airmesh-relay.env")
	_ = os.WriteFile(p, []byte("# comment\nAIRMESH_TEST_KEY=fromfile\nAIRMESH_TEST_PRESET=ignored\n"), 0o600)
	t.Setenv("AIRMESH_TEST_KEY", "")
	t.Setenv("AIRMESH_TEST_PRESET", "already-set")
	loadRelayEnvFile(p)
	if os.Getenv("AIRMESH_TEST_KEY") != "fromfile" {
		t.Fatalf("expected fromfile, got %q", os.Getenv("AIRMESH_TEST_KEY"))
	}
	if os.Getenv("AIRMESH_TEST_PRESET") != "already-set" {
		t.Fatalf("preset env var overwritten: %q", os.Getenv("AIRMESH_TEST_PRESET"))
	}
}

func TestMeshRelayHMACAuthAndDelivery(t *testing.T) {
	key := []byte("super-secret-relay-key-1234567890")
	// Reserve free TCP port cleanly.
	tmp, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	addr := tmp.Addr().String()
	_ = tmp.Close()

	gotCh := make(chan string, 1)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	recv := newMeshRelay(addr, nil, key, func(sessionID, srcNode, b64 string) {
		gotCh <- sessionID + ":" + srcNode + ":" + b64
	})
	recv.start(ctx)
	time.Sleep(50 * time.Millisecond)

	// Valid key delivers frame.
	sender := newMeshRelay("", []string{addr}, key, nil)
	payload := base64.StdEncoding.EncodeToString([]byte("hello-rf-frame"))
	sender.broadcast("9", "116", payload)
	select {
	case got := <-gotCh:
		want := "9:116:" + payload
		if got != want {
			t.Fatalf("got %q, want %q", got, want)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for relayed frame")
	}

	// Wrong key must be dropped silently (fail closed).
	badSender := newMeshRelay("", []string{addr}, []byte("wrong-key-value-99999999999999"), nil)
	badSender.broadcast("9", "116", payload)
	select {
	case got := <-gotCh:
		t.Fatalf("unexpected delivery with bad HMAC key: %q", got)
	case <-time.After(200 * time.Millisecond):
	}
}

func TestMultiSessionRelayLoopbackBridge(t *testing.T) {
	key := []byte("multi-session-loopback-hmac-key-0123456789")
	tmpDir := t.TempDir()
	sockA := filepath.Join(tmpDir, "rx-a.sock")
	sockB := filepath.Join(tmpDir, "rx-b.sock")

	freeAddr := func() string {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatalf("reserve tcp port: %v", err)
		}
		a := ln.Addr().String()
		_ = ln.Close()
		return a
	}
	addrA, addrB := freeAddr(), freeAddr()

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	// Two independent per-host --arbiter RX bridges (simulating Master + Satellite).
	type rxItem struct{ sid, src, b64 string }
	rxACh := make(chan rxItem, 256)
	rxBCh := make(chan rxItem, 256)
	serveArbiterRXBridge(ctx, sockA, func(sid, src, b64 string) {
		rxACh <- rxItem{sid: sid, src: src, b64: b64}
	})
	serveArbiterRXBridge(ctx, sockB, func(sid, src, b64 string) {
		rxBCh <- rxItem{sid: sid, src: src, b64: b64}
	})

	relayA := newMeshRelay(addrA, []string{addrB}, key, func(sid, src, b64 string) {
		forwardToLocalArbiter(sockA, sid, src, b64)
	})
	relayB := newMeshRelay(addrB, []string{addrA}, key, func(sid, src, b64 string) {
		forwardToLocalArbiter(sockB, sid, src, b64)
	})
	relayA.start(ctx)
	relayB.start(ctx)
	time.Sleep(80 * time.Millisecond)

	const perSession = 20
	wantA := make(map[string]bool, perSession*2)
	wantB := make(map[string]bool, perSession*2)

	// Concurrently fire sessions 101 & 102 from both directions.
	done := make(chan struct{}, 2)
	go func() {
		for _, sid := range []string{"101", "102"} {
			for i := 0; i < perSession; i++ {
				p := base64.StdEncoding.EncodeToString([]byte("A->" + sid + ":" + string(rune('a'+(i%26)))))
				relayA.broadcast(sid, "11", p)
				time.Sleep(2 * time.Millisecond)
			}
		}
		done <- struct{}{}
	}()
	go func() {
		for _, sid := range []string{"101", "102"} {
			for i := 0; i < perSession; i++ {
				p := base64.StdEncoding.EncodeToString([]byte("B->" + sid + ":" + string(rune('A'+(i%26)))))
				relayB.broadcast(sid, "22", p)
				time.Sleep(2 * time.Millisecond)
			}
		}
		done <- struct{}{}
	}()
	for _, sid := range []string{"101", "102"} {
		for i := 0; i < perSession; i++ {
			wantB[sid+":11:"+base64.StdEncoding.EncodeToString([]byte("A->"+sid+":"+string(rune('a'+(i%26)))))] = true
			wantA[sid+":22:"+base64.StdEncoding.EncodeToString([]byte("B->"+sid+":"+string(rune('A'+(i%26)))))] = true
		}
	}
	<-done
	<-done

	drain := func(name string, ch <-chan rxItem, want map[string]bool, wantSrc string) {
		deadline := time.After(4 * time.Second)
		got := make(map[string]bool, len(want))
		for len(got) < len(want) {
			select {
			case it := <-ch:
				if it.src != wantSrc {
					t.Fatalf("%s received unexpected src (possible loop/bleed): %+v", name, it)
				}
				if it.sid != "101" && it.sid != "102" {
					t.Fatalf("%s received unexpected session_id: %+v", name, it)
				}
				raw, err := base64.StdEncoding.DecodeString(it.b64)
				if err != nil {
					t.Fatalf("%s bad base64: %v", name, err)
				}
				// Verify zero cross-session payload bleed.
				if !((it.sid == "101" && string(raw[3:6]) == "101") || (it.sid == "102" && string(raw[3:6]) == "102")) {
					t.Fatalf("%s cross-session bleed: sid=%s payload=%q", name, it.sid, string(raw))
				}
				got[it.sid+":"+it.src+":"+it.b64] = true
			case <-deadline:
				t.Fatalf("%s timed out: got %d/%d frames", name, len(got), len(want))
			}
		}
		for k := range want {
			if !got[k] {
				t.Fatalf("%s missing frame %s", name, k)
			}
		}
	}
	drain("bridgeA", rxACh, wantA, "22")
	drain("bridgeB", rxBCh, wantB, "11")
}
