package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"log"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	relayMaxFrame    = 128 << 10
	airmeshRXSockDef = "/run/pnetlab/airmesh-rx.sock"
)

// loadRelayEnvFile loads KEY=VALUE pairs from path without overriding existing env vars.
func loadRelayEnvFile(path string) {
	b, err := os.ReadFile(path)
	if err != nil {
		return
	}
	for _, raw := range strings.Split(string(b), "\n") {
		line := strings.TrimSpace(raw)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		k = strings.TrimSpace(k)
		v = strings.Trim(strings.TrimSpace(v), `"'`)
		if k != "" && os.Getenv(k) == "" {
			_ = os.Setenv(k, v)
		}
	}
}

type rxBridgeMsg struct {
	SessionID string `json:"session_id"`
	SrcNode   string `json:"src_node"`
	B64       string `json:"b64"`
}

// forwardToLocalArbiter delivers authenticated remote frames to the transient --arbiter process.
func forwardToLocalArbiter(sockPath, sessionID, srcNode, b64 string) {
	if sockPath == "" {
		sockPath = airmeshRXSockDef
	}
	c, err := net.DialTimeout("unix", sockPath, 200*time.Millisecond)
	if err != nil {
		return
	}
	defer c.Close()
	_ = c.SetWriteDeadline(time.Now().Add(200 * time.Millisecond))
	_ = json.NewEncoder(c).Encode(rxBridgeMsg{SessionID: sessionID, SrcNode: srcNode, B64: b64})
}

func serveArbiterRXBridge(ctx context.Context, sockPath string, onFrame func(sessionID, srcNode, b64 string)) {
	if sockPath == "" {
		sockPath = airmeshRXSockDef
	}
	_ = os.Remove(sockPath)
	ln, err := net.Listen("unix", sockPath)
	if err != nil {
		log.Printf("pnet-airmesh rx bridge %s unavailable: %v", sockPath, err)
		return
	}
	_ = os.Chmod(sockPath, 0o600)
	go func() {
		<-ctx.Done()
		_ = ln.Close()
		_ = os.Remove(sockPath)
	}()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func(conn net.Conn) {
				defer conn.Close()
				var msg rxBridgeMsg
				if json.NewDecoder(io.LimitReader(conn, relayMaxFrame)).Decode(&msg) == nil && msg.B64 != "" {
					onFrame(msg.SessionID, msg.SrcNode, msg.B64)
				}
			}(c)
		}
	}()
}

func loadRelayKey() []byte {
	raw := strings.TrimSpace(os.Getenv("AIRMESH_RELAY_KEY"))
	if raw == "" {
		if b, err := os.ReadFile("/etc/eve-pnet/airmesh-relay.key"); err == nil {
			raw = strings.TrimSpace(string(b))
		}
	}
	if len(raw) < 16 {
		return nil
	}
	return []byte(raw)
}

func signRelayPacket(key, pkt []byte) []byte {
	mac := hmac.New(sha256.New, key)
	mac.Write(pkt)
	sig := mac.Sum(nil) // 32 bytes
	out := make([]byte, 4+32+len(pkt))
	binary.BigEndian.PutUint32(out[0:4], uint32(32+len(pkt)))
	copy(out[4:36], sig)
	copy(out[36:], pkt)
	return out
}

func readSignedRelayPacket(r io.Reader, key []byte) ([]byte, error) {
	var lenBuf [4]byte
	if _, err := io.ReadFull(r, lenBuf[:]); err != nil {
		return nil, err
	}
	n := int(binary.BigEndian.Uint32(lenBuf[:]))
	if n < 32+17 || n > relayMaxFrame {
		return nil, errors.New("invalid relay frame length")
	}
	buf := make([]byte, n)
	if _, err := io.ReadFull(r, buf); err != nil {
		return nil, err
	}
	sig := buf[:32]
	pkt := buf[32:]
	mac := hmac.New(sha256.New, key)
	mac.Write(pkt)
	if !hmac.Equal(sig, mac.Sum(nil)) {
		return nil, errors.New("relay HMAC authentication failed")
	}
	return pkt, nil
}

type meshRelay struct {
	key       []byte
	listen    string
	peers     []string
	onReceive func(sessionID string, srcNode string, b64 string)

	mu   sync.Mutex
	seen map[string]time.Time // lightweight loop guard
}

func newMeshRelay(listen string, peers []string, key []byte, onReceive func(sessionID, srcNode, b64 string)) *meshRelay {
	cleanPeers := make([]string, 0, len(peers))
	for _, p := range peers {
		p = strings.TrimSpace(p)
		if p != "" {
			cleanPeers = append(cleanPeers, p)
		}
	}
	return &meshRelay{
		key:       key,
		listen:    strings.TrimSpace(listen),
		peers:     cleanPeers,
		onReceive: onReceive,
		seen:      make(map[string]time.Time),
	}
}

func (mr *meshRelay) start(ctx context.Context) {
	if len(mr.key) == 0 || mr.listen == "" {
		return
	}
	ln, err := net.Listen("tcp", mr.listen)
	if err != nil {
		log.Printf("pnet-airmesh relay listen %s failed: %v", mr.listen, err)
		return
	}
	log.Printf("pnet-airmesh HMAC relay listening on %s (peers=%v)", mr.listen, mr.peers)
	go func() {
		<-ctx.Done()
		_ = ln.Close()
	}()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go mr.handleConn(c)
		}
	}()
}

func (mr *meshRelay) handleConn(c net.Conn) {
	defer c.Close()
	_ = c.SetReadDeadline(time.Now().Add(10 * time.Second))
	pkt, err := readSignedRelayPacket(c, mr.key)
	if err != nil {
		return
	}
	sid, src, _, _, flags, payload, err := DecodeRelayPacket(pkt)
	if err != nil || flags&0x01 == 0 || len(payload) == 0 {
		return
	}
	if mr.onReceive != nil {
		mr.onReceive(strconv.FormatUint(uint64(sid), 10), strconv.FormatUint(uint64(src), 10), base64.StdEncoding.EncodeToString(payload))
	}
}

func (mr *meshRelay) broadcast(sessionID, srcNode, b64 string) {
	if len(mr.key) == 0 || len(mr.peers) == 0 {
		return
	}
	raw, err := base64.StdEncoding.DecodeString(b64)
	if err != nil || len(raw) == 0 {
		return
	}
	sid, _ := strconv.ParseUint(sessionID, 10, 32)
	nid, _ := strconv.ParseUint(srcNode, 10, 32)
	// flags=0x01 marks frame as cross-host relayed (never re-broadcasted by peer!).
	pkt := EncodeRelayPacket(uint32(sid), uint32(nid), 0, 200, 0x01, raw)
	wire := signRelayPacket(mr.key, pkt)
	for _, peer := range mr.peers {
		go func(addr string) {
			c, derr := net.DialTimeout("tcp", addr, 800*time.Millisecond)
			if derr != nil {
				return
			}
			defer c.Close()
			_ = c.SetWriteDeadline(time.Now().Add(800 * time.Millisecond))
			_, _ = c.Write(wire)
		}(peer)
	}
}
