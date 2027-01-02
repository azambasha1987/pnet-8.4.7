package main

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"eve-pnet/internal/auth"
)

func TestResolveOSHint(t *testing.T) {
	cases := []struct {
		tmpl, ntype, want string
		ok                bool
	}{
		{"vios", "qemu", "ios", true},
		{"c8000v", "qemu", "ios", true},
		{"iol", "iol", "ios", true},
		{"nxosv9k", "qemu", "nxos", true},
		{"veos", "qemu", "eos", true},
		{"asav", "qemu", "asa", true},
		{"vpcs-ng", "vpcs-ng", "vpcs", true},
		{"ubuntu", "docker", "linux", true},
		{"mystery-fw", "qemu", "wire-only", false},
	}
	for _, tc := range cases {
		got, ok := resolveOSHint(tc.tmpl, tc.ntype)
		if got != tc.want || ok != tc.ok {
			t.Fatalf("resolveOSHint(%q,%q) = (%q,%v), want (%q,%v)", tc.tmpl, tc.ntype, got, ok, tc.want, tc.ok)
		}
	}
}

func TestFilterTelnetIAC(t *testing.T) {
	in := []byte{0xff, 251, 1, 0xff, 253, 31, 'R', '1', '#', 0xff, 0xff}
	cl, rep := filterTelnetIAC(in)
	if string(cl) != "R1#\xff" {
		t.Fatalf("clean = %q, want %q", cl, "R1#\xff")
	}
	if len(rep) != 6 || rep[1] != 254 || rep[4] != 252 {
		t.Fatalf("unexpected IAC replies: %v", rep)
	}
}

func TestParseSyslogHit(t *testing.T) {
	ios := "<134>Dec 31 10:00:01 R1 %SEC-6-IPACCESSLOGP: list BLOCK-WEB denied tcp 10.10.1.10(54321) -> 10.10.2.10(443), 1 packet"
	h := parseSyslogHit("192.168.1.50", 1700000000, ios)
	if h == nil || h.ACLName != "BLOCK-WEB" || h.Action != "deny" || h.SrcIP != "10.10.1.10" || h.DstIP != "10.10.2.10" || h.Dport == nil || *h.Dport != 443 {
		t.Fatalf("unexpected IOS hit: %+v", h)
	}
	asa := "%ASA-4-106023: Deny udp src inside:10.1.1.2/1234 dst outside:8.8.8.8/53 by access-group IN"
	ha := parseSyslogHit("192.168.1.51", 1700000001, asa)
	if ha == nil || ha.Action != "deny" || ha.Proto != "udp" || ha.Dport == nil || *ha.Dport != 53 {
		t.Fatalf("unexpected ASA hit: %+v", ha)
	}
	ipt := "kernel: ACL-DROP IN=eth0 SRC=10.10.1.10 DST=10.10.2.10 PROTO=TCP SPT=51234 DPT=443"
	hi := parseSyslogHit("192.168.1.52", 1700000002, ipt)
	if hi == nil || hi.Action != "deny" || hi.Proto != "tcp" || hi.Dport == nil || *hi.Dport != 443 {
		t.Fatalf("unexpected iptables hit: %+v", hi)
	}
}

func TestIOSLoggingHostLine(t *testing.T) {
	if got := iosLoggingHostLine("192.168.1.23", 514); got != "logging host 192.168.1.23" {
		t.Fatalf("port 514 = %q", got)
	}
	if got := iosLoggingHostLine("192.168.1.23", 0); got != "logging host 192.168.1.23" {
		t.Fatalf("port 0 = %q", got)
	}
	if got := iosLoggingHostLine("192.168.1.23", 45143); got != "logging host 192.168.1.23 transport udp port 45143" {
		t.Fatalf("non-514 port = %q", got)
	}
	rev := pushedNodeRevert{HostIP: "192.168.1.23", Port: 45143}
	if got := "no " + iosLoggingHostLine(rev.HostIP, rev.Port); got != "no logging host 192.168.1.23 transport udp port 45143" {
		t.Fatalf("revert line = %q", got)
	}
}

func TestACLSyslogSessionStopConcurrentWait(t *testing.T) {
	origHook := runConsoleBatchHook
	defer func() { runConsoleBatchHook = origHook }()

	started := make(chan struct{})
	release := make(chan struct{})
	var calls int
	runConsoleBatchHook = func(srv *server, ctx context.Context, addr, osHint string, cmds []string, configMode bool) (map[string]string, error) {
		calls++
		if calls == 1 {
			close(started)
			<-release
		}
		return nil, errors.New("mock revert error")
	}

	ss := &aclSyslogSession{
		stopDone: make(chan struct{}),
		active:   true,
		pushed: []pushedNodeRevert{
			{NodeID: "1", NodeName: "R1", Addr: "127.0.0.1:32769", OSHint: "ios", HostIP: "192.168.1.10", Port: 514},
		},
	}
	srv := &server{}

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		ss.stop(srv)
	}()

	<-started
	secondReturned := make(chan []string, 1)
	go func() {
		ss.stop(srv)
		ss.mu.Lock()
		warns := append([]string(nil), ss.revertWarns...)
		ss.mu.Unlock()
		secondReturned <- warns
	}()

	select {
	case warns := <-secondReturned:
		t.Fatalf("concurrent stop() returned before revert completed: warns=%v", warns)
	case <-time.After(60 * time.Millisecond):
	}

	close(release)
	wg.Wait()
	warns := <-secondReturned
	if len(warns) != 1 || !strings.Contains(warns[0], "auto-revert failed") {
		t.Fatalf("expected second stop() caller to observe revert_warnings, got %v", warns)
	}
}

func TestResolveNodeConsoleAddrSatelliteHostsTable(t *testing.T) {
	origSQL := sqliteQueryFn
	defer func() { sqliteQueryFn = origSQL }()

	srv := &server{}
	sess := &auth.LabSession{Session: 5}

	// Satellite host_id=2 resolves via hosts.host_ip instead of falling back to 127.0.0.1.
	sqliteQueryFn = func(ctx context.Context, dbPath, q string) (string, error) {
		if strings.Contains(q, "FROM node_sessions") {
			return "32777|2", nil
		}
		if strings.Contains(q, "FROM hosts") && strings.Contains(q, "host_id=2") {
			return "192.168.1.18", nil
		}
		return "", errors.New("unexpected query: " + q)
	}
	addr, err := srv.resolveNodeConsoleAddr(context.Background(), sess, auth.NodeSummary{}, "1")
	if err != nil || addr != "192.168.1.18:32777" {
		t.Fatalf("expected 192.168.1.18:32777, got %q err=%v", addr, err)
	}

	// Missing satellite host IP returns error rather than wrong 127.0.0.1.
	sqliteQueryFn = func(ctx context.Context, dbPath, q string) (string, error) {
		if strings.Contains(q, "FROM node_sessions") {
			return "32777|3", nil
		}
		return "", errors.New("not found")
	}
	if got, err := srv.resolveNodeConsoleAddr(context.Background(), sess, auth.NodeSummary{}, "1"); err == nil {
		t.Fatalf("expected error when satellite host IP missing, got %q", got)
	}

	// Master host_id=1 uses 127.0.0.1.
	sqliteQueryFn = func(ctx context.Context, dbPath, q string) (string, error) {
		return "32769|1", nil
	}
	addr, err = srv.resolveNodeConsoleAddr(context.Background(), sess, auth.NodeSummary{}, "1")
	if err != nil || addr != "127.0.0.1:32769" {
		t.Fatalf("expected 127.0.0.1:32769, got %q err=%v", addr, err)
	}
}
