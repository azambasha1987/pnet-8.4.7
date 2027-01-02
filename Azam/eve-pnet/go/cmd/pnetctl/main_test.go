package main

import (
	"bytes"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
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

func TestValidateSpecAndJUnitFileAndBadSubcommands(t *testing.T) {
	var seenPaths []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenPaths = append(seenPaths, r.Method+" "+r.URL.RequestURI())
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"data":{"ok":true}}`))
	}))
	defer srv.Close()

	tmp := t.TempDir()
	specFile := filepath.Join(tmp, "lab.yaml")
	if err := os.WriteFile(specFile, []byte("schema: pnetlab/v2\nname: Demo\nnodes:\n  - id: \"1\"\n    name: R1\n    template: iol\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	junitPath := filepath.Join(tmp, "junit-pnetlab.xml")

	var out, errBuf bytes.Buffer
	rc := run([]string{"--url", srv.URL, "--token", "tok1", "validate", "-spec", specFile, "-junit-file", junitPath}, &out, &errBuf)
	if rc != 0 {
		t.Fatalf("validate -spec -junit-file returned rc=%d stderr=%s", rc, errBuf.String())
	}
	jb, err := os.ReadFile(junitPath)
	if err != nil {
		t.Fatalf("read junit file: %v", err)
	}
	if !strings.Contains(string(jb), `failures="0"`) || !strings.Contains(string(jb), `lab_spec_import`) || !strings.Contains(string(jb), `lab_size_api`) {
		t.Fatalf("unexpected JUnit output:\n%s", string(jb))
	}
	if len(seenPaths) != 1 || seenPaths[0] != "POST /api/v2/labs/size" {
		t.Fatalf("unexpected API calls: %v", seenPaths)
	}

	// Selftest without --url works.
	out.Reset()
	errBuf.Reset()
	if rc := run([]string{"--junit", "validate", "--selftest"}, &out, &errBuf); rc != 0 || !strings.Contains(out.String(), "pnetctl-selftest") {
		t.Fatalf("selftest failed: rc=%d out=%s err=%s", rc, out.String(), errBuf.String())
	}

	// Invalid/incomplete subcommands return exit code 2.
	for _, bad := range [][]string{
		{"--url", srv.URL, "token"},
		{"--url", srv.URL, "token", "rotate"},
		{"--url", srv.URL, "lab", "bogus"},
		{"--url", srv.URL, "cli", "run", "1", "1"},
		{"--url", srv.URL, "jobs", "bogus"},
		{"--url", srv.URL, "wireless", "poller"},
	} {
		out.Reset()
		errBuf.Reset()
		if rc := run(bad, &out, &errBuf); rc != 2 {
			t.Fatalf("expected exit 2 for %v, got %d (out=%s err=%s)", bad, rc, out.String(), errBuf.String())
		}
	}

	// URL escaping on interpolated parameters.
	seenPaths = nil
	out.Reset()
	errBuf.Reset()
	if rc := run([]string{"--url", srv.URL, "lab", "export", "a/b", "pnet yaml"}, &out, &errBuf); rc != 0 {
		t.Fatalf("escaped export failed: rc=%d err=%s", rc, errBuf.String())
	}
	if len(seenPaths) != 1 || seenPaths[0] != "GET /api/v2/labs/a%2Fb/export?format=pnet+yaml" {
		t.Fatalf("expected URL-escaped path/query, got %v", seenPaths)
	}
}
