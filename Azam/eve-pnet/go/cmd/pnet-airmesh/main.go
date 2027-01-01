package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net"
	"os"
	"os/signal"
	"runtime/debug"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/snoop"
	"eve-pnet/internal/wirelessctl"
)

var buildVersion = "2.1.4-8.4.6"

// bus isolates every wireless lab session strictly by sessionID (zero cross-lab bleed!).
type sessionHub struct {
	mu       sync.RWMutex
	sessions map[string]map[string]chan string // sessionID -> nodeKey -> queued frames
	snooper  *snoop.Store
}

func newSessionHub() *sessionHub {
	return &sessionHub{
		sessions: make(map[string]map[string]chan string),
		snooper:  snoop.NewStore(),
	}
}

func (h *sessionHub) flood(sessionID, srcKey, b64 string) {
	h.mu.RLock()
	peers := h.sessions[sessionID]
	for k, ch := range peers {
		if k == srcKey {
			continue
		}
		select {
		case ch <- b64:
		default:
		}
	}
	h.mu.RUnlock()
}

func serveCtlSocket(ctx context.Context, path string, wstore *wirelessctl.Store) {
	_ = os.Remove(path)
	ln, err := net.Listen("unix", path)
	if err != nil {
		log.Printf("airmesh ctl socket %s unavailable: %v", path, err)
		return
	}
	_ = os.Chmod(path, 0o600)
	go func() {
		<-ctx.Done()
		_ = ln.Close()
		_ = os.Remove(path)
	}()
	for {
		c, err := ln.Accept()
		if err != nil {
			return
		}
		go func(conn net.Conn) {
			defer conn.Close()
			var req struct {
				Op    string            `json:"op"`
				SID   string            `json:"session_id"`
				NID   string            `json:"node_id"`
				Model wirelessctl.Model `json:"model"`
				Pos   wirelessctl.Pos   `json:"pos"`
			}
			if err := json.NewDecoder(conn).Decode(&req); err != nil {
				return
			}
			switch req.Op {
			case "set_model":
				_, _ = wstore.SetModel(req.SID, req.Model)
				_ = json.NewEncoder(conn).Encode(map[string]any{"ok": true})
			case "move":
				wstore.MoveNode(req.SID, req.NID, req.Pos)
				_ = json.NewEncoder(conn).Encode(map[string]any{"ok": true})
			case "ping":
				_ = json.NewEncoder(conn).Encode(map[string]any{"ok": true, "version": buildVersion})
			default:
				_ = json.NewEncoder(conn).Encode(map[string]any{"ok": false, "error": "unknown op"})
			}
		}(c)
	}
}

func main() {
	if os.Getenv("GOMEMLIMIT") == "" {
		debug.SetMemoryLimit(24 << 20)
	}
	if os.Getenv("GOGC") == "" {
		debug.SetGCPercent(25)
	}
	var (
		versionFlag = flag.Bool("version", false, "Print version and exit")
		arbiterFlag = flag.Bool("arbiter", false, "Run live virtio-port airduct arbiter (drop-in replacement for airhandler.py)")
		shadowCheck = flag.Bool("shadow-check", false, "Run byte-level airduct wire-parity check against fixtures and exit")
		fixturesDir = flag.String("fixtures", "/usr/local/share/eve-pnet/airduct-fixtures", "Directory containing airduct shadow-check JSON fixtures")
		ctlSock     = flag.String("ctl-sock", "/run/pnetlab/airmesh.ctl", "Unix control socket for <50ms hot RF updates")
		relayListen = flag.String("relay-listen", "", "Optional pnwg0/mTLS cluster relay listen address (e.g. 10.250.0.1:9055)")
		hostID      = flag.Int("host-id", 0, "Cluster host ID (0=master, 1..32=satellite)")
	)
	flag.Parse()

	if *versionFlag {
		fmt.Println("pnet-airmesh", buildVersion)
		return
	}
	if *shadowCheck {
		if err := RunShadowCheck(*fixturesDir); err != nil {
			fmt.Fprintf(os.Stderr, "[SHADOW-CHECK FAIL] %v\n", err)
			os.Exit(1)
		}
		fmt.Printf("[SHADOW-CHECK OK] pnet-airmesh %s passed airduct wire-parity fixtures (%s)\n", buildVersion, *fixturesDir)
		return
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	loadRelayEnvFile("/etc/eve-pnet/airmesh-relay.env")
	effHostID := *hostID
	if effHostID == 0 {
		if n, err := strconv.Atoi(strings.TrimSpace(os.Getenv("AIRMESH_HOST_ID"))); err == nil && n > 0 {
			effHostID = n
		}
	}
	hub := newSessionHub()
	wstore := wirelessctl.NewStore(common.DataRoot, hub.snooper)
	if *arbiterFlag {
		if err := runArbiter(ctx, loadArbiterConfig(effHostID), wstore); err != nil {
			log.Fatalf("pnet-airmesh arbiter failed: %v", err)
		}
		return
	}
	go serveCtlSocket(ctx, *ctlSock, wstore)

	effListen := *relayListen
	if effListen == "" {
		effListen = strings.TrimSpace(os.Getenv("AIRMESH_RELAY_LISTEN"))
	}
	rxSock := strings.TrimSpace(os.Getenv("AIRMESH_RX_SOCK"))
	if relayKey := loadRelayKey(); len(relayKey) > 0 && effListen != "" {
		peers := strings.Split(strings.TrimSpace(os.Getenv("AIRMESH_RELAY_PEERS")), ",")
		mr := newMeshRelay(effListen, peers, relayKey, func(sessionID, srcNode, b64 string) {
			forwardToLocalArbiter(rxSock, sessionID, srcNode, b64)
		})
		mr.start(ctx)
		log.Printf("pnet-airmesh %s daemon relay active on %s -> %s (host_id=%d)", buildVersion, effListen, airmeshRXSockDef, effHostID)
	}
	log.Printf("pnet-airmesh %s ready (GOMEMLIMIT=24MiB, zero cross-lab bleed)", buildVersion)
	t := time.NewTicker(30 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			_ = hub
		}
	}
}
