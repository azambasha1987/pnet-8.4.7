package pcapctl

import (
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
