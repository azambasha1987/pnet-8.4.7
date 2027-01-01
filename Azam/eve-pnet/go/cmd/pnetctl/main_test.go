package main

import (
	"strings"
	"testing"
)

func TestRenderJUnit(t *testing.T) {
	xmlOut, fails := RenderJUnit("ci-suite", map[string]string{"ospf": "", "bgp": "neighbor down"})
	if fails != 1 {
		t.Fatalf("expected 1 failure, got %d", fails)
	}
	s := string(xmlOut)
	if !strings.Contains(s, `failures="1"`) || !strings.Contains(s, `neighbor down`) {
		t.Fatalf("unexpected JUnit XML: %s", s)
	}
}
