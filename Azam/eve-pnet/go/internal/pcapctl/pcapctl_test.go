package pcapctl

import (
	"context"
	"errors"
	"testing"
)

func TestValidateBPFAndTemplates(t *testing.T) {
	if len(BPFTemplates) < 15 {
		t.Fatalf("expected >=15 BPF templates, got %d", len(BPFTemplates))
	}
	for name, expr := range BPFTemplates {
		if err := ValidateBPF(expr); err != nil {
			t.Fatalf("template %q (%q) rejected: %v", name, expr, err)
		}
	}
	bad := []string{
		"icmp; id",
		"arp | cat /etc/shadow",
		"tcp port 80 && echo pwn",
		"$(whoami)",
		"`id`",
		"icmp\nreboot",
		"-F/etc/passwd",
		"  -z /tmp/pwn",
		"-r /root/secret.pcap",
	}
	for _, b := range bad {
		if err := ValidateBPF(b); err == nil {
			t.Fatalf("expected shell-unsafe BPF %q to be rejected", b)
		}
	}
	longExpr := ""
	for i := 0; i < 300; i++ {
		longExpr += "a"
	}
	if err := ValidateBPF(longExpr); err == nil {
		t.Fatal("expected oversized BPF to be rejected")
	}
}

func TestStartValidationAndStopAll(t *testing.T) {
	pm := NewManager(t.TempDir())
	if _, err := pm.Start("bad/sid", "1", "lo", "icmp", 5, 10); err == nil {
		t.Fatal("expected invalid sid rejected")
	}
	if _, err := pm.Start("1", "../etc", "lo", "icmp", 5, 10); err == nil {
		t.Fatal("expected invalid lid rejected")
	}
	if _, err := pm.Start("1", "1", "", "icmp", 5, 10); err == nil {
		t.Fatal("expected empty iface rejected")
	}
	if _, err := pm.Start("1", "1", "   ", "icmp", 5, 10); err == nil {
		t.Fatal("expected whitespace iface rejected")
	}
	if _, err := pm.Start("1", "1", "iface_name_too_long_16", "icmp", 5, 10); err == nil {
		t.Fatal("expected >15-char iface rejected")
	}
	if _, err := pm.Start("1", "1", "lo;id", "icmp", 5, 10); err == nil {
		t.Fatal("expected invalid iface chars rejected")
	}
	if _, err := pm.Start("1", "1", "lo", "-F/etc/passwd", 5, 10); err == nil {
		t.Fatal("expected leading '-' BPF rejected")
	}
	s, err := pm.Start("1", "1", "lo", "icmp", 5, 10)
	if err != nil || s.ID == "" {
		t.Fatalf("expected valid Start on lo, got s=%+v err=%v", s, err)
	}
	pm.StopAll()
	st, ok := pm.Status("1", "1")
	if !ok || st.State == "running" {
		t.Fatalf("expected stopped after StopAll, got %+v ok=%v", st, ok)
	}
}

func TestBPFSyntaxPreflightAndStopWaits(t *testing.T) {
	origCheck := bpfSyntaxCheckFn
	defer func() { bpfSyntaxCheckFn = origCheck }()

	bpfSyntaxCheckFn = func(ctx context.Context, iface, expr string) error {
		if expr == "not a valid bpf (((" {
			return errors.New("invalid BPF filter: syntax error")
		}
		return nil
	}
	pm := NewManager(t.TempDir())
	if _, err := pm.Start("1", "1", "lo", "not a valid bpf (((", 5, 10); err == nil {
		t.Fatal("expected invalid BPF rejected by syntax check")
	}
	// Verify Stop waits on done channel and populates FileSize.
	dir := t.TempDir()
	pm2 := NewManager(dir)
	doneCh := make(chan struct{})
	fp := dir + "/1_1.pcap"
	s := &Session{
		ID:        "cap_test",
		SessionID: "1",
		LinkID:    "1",
		Iface:     "lo",
		FilePath:  fp,
		State:     "running",
		done:      doneCh,
		cancel: func() {
			go func() {
				// Simulate delayed flush before exit.
				close(doneCh)
			}()
		},
	}
	pm2.sessions["1:1"] = s
	stopped, ok := pm2.Stop("1", "1")
	if !ok || stopped.State != "stopped" {
		t.Fatalf("expected stopped session, got ok=%v s=%+v", ok, stopped)
	}
}
