package apiv2

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/pat"
	"eve-pnet/internal/wirelessctl"
)

func TestOpenAPICoversAllRoutesAndReliabilityHeaders(t *testing.T) {
	// Drift gate: unique operationIds & valid scope definitions across entire RouteCatalog.
	seenOp := map[string]bool{}
	validScope := map[string]bool{"": true}
	for _, sc := range pat.AllScopes {
		validScope[sc] = true
	}
	for _, rd := range RouteCatalog {
		if rd.OperationID == "" || seenOp[rd.OperationID] {
			t.Fatalf("duplicate or empty operationId: %+v", rd)
		}
		seenOp[rd.OperationID] = true
		if !validScope[rd.Scope] {
			t.Fatalf("invalid required scope %q on %s %s", rd.Scope, rd.Method, rd.Pattern)
		}
	}

	dir := t.TempDir()
	ps, err := pat.NewStore(dir)
	if err != nil {
		t.Fatalf("pat.NewStore: %v", err)
	}
	ac := auth.NewClient("http://127.0.0.1:1", "")
	ac.PATs = ps
	svc := NewService("2.0.0-8.4.7", "http://127.0.0.1:1", dir, ac, ps)

	// OpenAPI 3.1 served unauthenticated.
	req := httptest.NewRequest(http.MethodGet, "/api/v2/openapi.json", nil)
	rec := httptest.NewRecorder()
	svc.ServeHTTP(rec, req)
	if rec.Code != 200 || !strings.Contains(rec.Body.String(), `"openapi":"3.1.0"`) {
		t.Fatalf("openapi.json failed: %d %s", rec.Code, rec.Body.String())
	}

	// Mint admin PAT v2 and verify Idempotency-Key replay + ETag 412 + scope enforcement.
	_, rawAdmin, err := ps.Create("admin", "0", 1, true, pat.CreateRequest{Name: "adm", Preset: "full-admin", ExpiresDays: 30})
	if err != nil {
		t.Fatalf("mint admin PAT: %v", err)
	}
	_, rawRO, _ := ps.Create("bob", "1", 2, false, pat.CreateRequest{Name: "ro", Preset: "read-only", ExpiresDays: 30})

	// Read-only PAT denied on wireless write (403 insufficient_scope).
	wreq := httptest.NewRequest(http.MethodPut, "/api/v2/wireless/path-loss-model/1", bytes.NewBufferString(`{"channel_width_mhz":80}`))
	wreq.Header.Set("Authorization", "Bearer "+rawRO)
	wrec := httptest.NewRecorder()
	svc.ServeHTTP(wrec, wreq)
	if wrec.Code != 403 || !strings.Contains(wrec.Body.String(), "insufficient_scope") {
		t.Fatalf("expected 403 insufficient_scope, got %d %s", wrec.Code, wrec.Body.String())
	}

	// Idempotency-Key replay on POST /api/v2/tokens.
	body := `{"name":"ci-idem","preset":"ci-runner","expires_days":7}`
	r1 := httptest.NewRequest(http.MethodPost, "/api/v2/tokens", strings.NewReader(body))
	r1.Header.Set("Authorization", "Bearer "+rawAdmin)
	r1.Header.Set("Idempotency-Key", "idem-123")
	w1 := httptest.NewRecorder()
	svc.ServeHTTP(w1, r1)
	if w1.Code != 201 {
		t.Fatalf("1st idempotent POST failed: %d %s", w1.Code, w1.Body.String())
	}
	r2 := httptest.NewRequest(http.MethodPost, "/api/v2/tokens", strings.NewReader(body))
	r2.Header.Set("Authorization", "Bearer "+rawAdmin)
	r2.Header.Set("Idempotency-Key", "idem-123")
	w2 := httptest.NewRecorder()
	svc.ServeHTTP(w2, r2)
	if w2.Code != 201 || w2.Header().Get("X-Idempotent-Replay") != "true" || w1.Body.String() != w2.Body.String() {
		t.Fatalf("idempotency replay failed: code=%d hdr=%q", w2.Code, w2.Header().Get("X-Idempotent-Replay"))
	}

	// Stale ETag on PUT /api/v2/labs/{uuid}/staging returns 412.
	sr := httptest.NewRequest(http.MethodPut, "/api/v2/labs/11111111-2222-3333-4444-555555555555/staging", bytes.NewBufferString(`{"enabled":true}`))
	sr.Header.Set("Authorization", "Bearer "+rawAdmin)
	sr.Header.Set("If-Match", `"stale-etag"`)
	sw := httptest.NewRecorder()
	svc.ServeHTTP(sw, sr)
	if sw.Code != http.StatusPreconditionFailed {
		t.Fatalf("expected 412 ETag mismatch, got %d %s", sw.Code, sw.Body.String())
	}

	// Sizing endpoint returns KSM savings (solo nxosv9k uses 0.85 factor near live 5,466 MiB).
	szr := httptest.NewRequest(http.MethodPost, "/api/v2/labs/size", bytes.NewBufferString(`{"spec":"schema: pnetlab/v2\nnodes:\n  - id: \"1\"\n    name: \"NX1\"\n    template: \"nxosv9k\"\n    ram_mb: 6144\n"}`))
	szr.Header.Set("Authorization", "Bearer "+rawAdmin)
	szw := httptest.NewRecorder()
	svc.ServeHTTP(szw, szr)
	var out map[string]any
	_ = json.Unmarshal(szw.Body.Bytes(), &out)
	if szw.Code != 200 || out["data"] == nil {
		t.Fatalf("size endpoint failed: %d %s", szw.Code, szw.Body.String())
	}
	if dm, ok := out["data"].(map[string]any); ok {
		if est, _ := dm["estimated_rss_mb"].(float64); est < 5000 || est > 5700 {
			t.Fatalf("expected solo nxosv9k estimated_rss_mb ~5222, got %v", est)
		}
	}

	// Wireless truth POST endpoint wires Store.SetTruth and flips divergence_flag on links.
	wmReq := httptest.NewRequest(http.MethodPut, "/api/v2/wireless/path-loss-model/77",
		strings.NewReader(`{"band":"5","channel_width_mhz":80,"per_node_overrides":{"1":{"role":"ap","tx_dbm":20},"2":{"role":"client"}}}`))
	wmReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	wmRec := httptest.NewRecorder()
	svc.ServeHTTP(wmRec, wmReq)
	if wmRec.Code != 200 {
		t.Fatalf("wireless model PUT failed: %d %s", wmRec.Code, wmRec.Body.String())
	}
	svc.Wireless.MoveNode("77", "1", wirelessctl.Pos{X: 100, Y: 100})
	svc.Wireless.MoveNode("77", "2", wirelessctl.Pos{X: 150, Y: 100})
	// Read-only PAT denied on truth POST.
	tDeny := httptest.NewRequest(http.MethodPost, "/api/v2/wireless/truth/77", strings.NewReader(`{"node_id":"2","role":"sta","authorized":false}`))
	tDeny.Header.Set("Authorization", "Bearer "+rawRO)
	tdRec := httptest.NewRecorder()
	svc.ServeHTTP(tdRec, tDeny)
	if tdRec.Code != 403 {
		t.Fatalf("expected 403 on read-only truth POST, got %d", tdRec.Code)
	}
	// Wrong-PSK snapshot flips divergence_flag=true!
	tReq := httptest.NewRequest(http.MethodPost, "/api/v2/wireless/truth/77",
		strings.NewReader(`{"node_id":"2","role":"sta","wpa_state":"4WAY_HANDSHAKE","ssid":"CORP","authorized":false}`))
	tReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	tRec := httptest.NewRecorder()
	svc.ServeHTTP(tRec, tReq)
	if tRec.Code != 200 || !strings.Contains(tRec.Body.String(), `"divergence_flag":true`) || !strings.Contains(tRec.Body.String(), `"truth_verified":true`) {
		t.Fatalf("expected truth divergence flagged, got %d %s", tRec.Code, tRec.Body.String())
	}

	// Real .unl import -> disk persistence -> export round-trip (no fake stub!).
	svc.LabsDir = t.TempDir()
	impReq := httptest.NewRequest(http.MethodPost, "/api/v2/labs/import?format=pnet-yaml&path=Demo/core.unl",
		strings.NewReader("schema: pnetlab/v2\nid: 22222222-3333-4444-5555-666666666666\nname: CoreDemo\nnodes:\n  - id: \"1\"\n    name: \"R1\"\n    template: \"iol\"\n    ram_mb: 512\n"))
	impReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	impRec := httptest.NewRecorder()
	svc.ServeHTTP(impRec, impReq)
	if impRec.Code != 201 || !strings.Contains(impRec.Body.String(), `"saved_path":"/Demo/core.unl"`) {
		t.Fatalf("import persist failed: %d %s", impRec.Code, impRec.Body.String())
	}
	expReq := httptest.NewRequest(http.MethodGet, "/api/v2/labs/22222222-3333-4444-5555-666666666666/export?format=unl", nil)
	expReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	expRec := httptest.NewRecorder()
	svc.ServeHTTP(expRec, expReq)
	if expRec.Code != 200 || !strings.Contains(expRec.Body.String(), `name="CoreDemo"`) || !strings.Contains(expRec.Body.String(), `template="iol"`) {
		t.Fatalf("export real .unl failed: %d %s", expRec.Code, expRec.Body.String())
	}
	// Missing lab returns 404 (not fake stub).
	missReq := httptest.NewRequest(http.MethodGet, "/api/v2/labs/does-not-exist/export?format=unl", nil)
	missReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	missRec := httptest.NewRecorder()
	svc.ServeHTTP(missRec, missReq)
	if missRec.Code != 404 {
		t.Fatalf("expected 404 for missing lab export, got %d", missRec.Code)
	}
	svc.Close()
}

func TestIdempotencyCacheBoundedAndEvictsExpired(t *testing.T) {
	dir := t.TempDir()
	ps, err := pat.NewStore(dir)
	if err != nil {
		t.Fatalf("pat.NewStore: %v", err)
	}
	defer ps.Close()
	ac := auth.NewClient("http://127.0.0.1:1", "")
	ac.PATs = ps
	svc := NewService("2.0.0-8.4.7", "http://127.0.0.1:1", dir, ac, ps)
	defer svc.Close()

	_, rawAdmin, err := ps.Create("admin", "0", 1, true, pat.CreateRequest{Name: "adm2", Preset: "full-admin", ExpiresDays: 30, RPMLimit: 5000})
	if err != nil {
		t.Fatalf("mint admin PAT: %v", err)
	}
	// Seed 1 expired entry and confirm lookup drops it.
	svc.idempMu.Lock()
	svc.idemp["admin:/api/v2/sessions/1/bootstrap:expired-key"] = idemEntry{status: 200, body: []byte(`{}`), exp: time.Now().Add(-time.Minute)}
	svc.idempMu.Unlock()

	for i := 0; i < maxIdempEntries+25; i++ {
		req := httptest.NewRequest(http.MethodPost, "/api/v2/sessions/1/bootstrap", strings.NewReader(`{"nodes":[{"id":"1","hostname":"R1","template":"iol"}]}`))
		req.Header.Set("Authorization", "Bearer "+rawAdmin)
		req.Header.Set("Idempotency-Key", fmt.Sprintf("k-%d", i))
		rec := httptest.NewRecorder()
		svc.ServeHTTP(rec, req)
		if rec.Code != 200 {
			t.Fatalf("req %d failed: %d", i, rec.Code)
		}
	}
	// Trigger expired-key lookup eviction explicitly.
	exReq := httptest.NewRequest(http.MethodPost, "/api/v2/sessions/1/bootstrap", strings.NewReader(`{"nodes":[{"id":"1","hostname":"R1","template":"iol"}]}`))
	exReq.Header.Set("Authorization", "Bearer "+rawAdmin)
	exReq.Header.Set("Idempotency-Key", "expired-key")
	exRec := httptest.NewRecorder()
	svc.ServeHTTP(exRec, exReq)
	if exRec.Code != 200 || exRec.Header().Get("X-Idempotent-Replay") == "true" {
		t.Fatalf("expired idempotency entry should not replay: code=%d hdr=%q", exRec.Code, exRec.Header().Get("X-Idempotent-Replay"))
	}
	svc.idempMu.Lock()
	size := len(svc.idemp)
	ent := svc.idemp["admin:/api/v2/sessions/1/bootstrap:expired-key"]
	svc.idempMu.Unlock()
	if !time.Now().Before(ent.exp) {
		t.Fatal("expired idempotency entry was not replaced with fresh entry")
	}
	if size > maxIdempEntries {
		t.Fatalf("idempotency cache exceeded cap: got %d > %d", size, maxIdempEntries)
	}
}

func TestResolveLinkIfaceFromBridgeSysfs(t *testing.T) {
	orig := sysClassNetDir
	defer func() { sysClassNetDir = orig }()
	tmp := t.TempDir()
	sysClassNetDir = tmp

	// Missing bridge falls back to legacy vunl<sid>_<lid>
	if got := resolveLinkIface("1", "2"); got != "vunl1_2" {
		t.Fatalf("fallback got %q, want vunl1_2", got)
	}

	// Populated bridge resolves first sorted vunl<node>_<if> TAP (ignoring non-vunl / invalid names)
	brif := filepath.Join(tmp, "vnet1_1", "brif")
	if err := os.MkdirAll(brif, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, n := range []string{"eth9", "vunl2_0", "vunl1_0"} {
		if err := os.WriteFile(filepath.Join(brif, n), nil, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if got := resolveLinkIface("1", "1"); got != "vunl1_0" {
		t.Fatalf("bridge resolve got %q, want vunl1_0", got)
	}

	// Direct valid vunl<node>_<if> lid resolves directly when present in sysfs
	if err := os.WriteFile(filepath.Join(tmp, "vunl3_16"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if got := resolveLinkIface("1", "vunl3_16"); got != "vunl3_16" {
		t.Fatalf("direct TAP got %q, want vunl3_16", got)
	}

	// P2P lab XML lookup (handles both direct ifID and swapped IOL slot*16+port)
	if err := os.WriteFile(filepath.Join(tmp, "vunl7_16"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	unl := []byte(`<lab><topology><nodes><node id="2" type="iol"><interface id="1" network_id="9"/></node></nodes></topology></lab>`)
	if got := resolveIfaceFromUNL(unl, "9", map[string]string{"2": "7"}); got != "vunl7_16" {
		t.Fatalf("P2P IOL swapped TAP got %q, want vunl7_16", got)
	}
}
