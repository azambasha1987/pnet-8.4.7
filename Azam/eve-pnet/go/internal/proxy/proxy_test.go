package proxy

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/pat"
	"eve-pnet/internal/snoop"
	"eve-pnet/internal/wirelessctl"
)

func TestInjectLoaderIntoHTML(t *testing.T) {
	orig := []byte("<html><body><h1>PNETLab</h1></body></html>")
	once := InjectLoaderIntoHTML(orig)
	if !bytes.Contains(once, []byte(LoaderTag)) {
		t.Fatal("expected loader tag injected")
	}
	twice := InjectLoaderIntoHTML(once)
	if !bytes.Equal(once, twice) {
		t.Fatal("injection must be idempotent")
	}
}

func TestInjectStudioSkinMeta(t *testing.T) {
	orig := []byte(`<html><head><title>Login</title><script src="/assets-common/js/pnetlab-azam-skins.js"></script></head><body></body></html>`)
	// Not explicit -> untouched
	if got := InjectStudioSkinMeta(orig, false, "crimson-ops"); !bytes.Equal(got, orig) {
		t.Fatal("expected untouched HTML when explicit=false")
	}
	// Explicit skin -> injected right after <head> (BEFORE pnetlab-azam-skins.js!) and idempotent
	once := InjectStudioSkinMeta(orig, true, "crimson-ops")
	metaIdx := bytes.Index(once, []byte(`<meta name="azam-default-skin" content="crimson-ops">`))
	scriptIdx := bytes.Index(once, []byte(`pnetlab-azam-skins.js`))
	if metaIdx < 0 || scriptIdx < 0 || metaIdx > scriptIdx {
		t.Fatalf("expected studio skin meta tag before pnetlab-azam-skins.js, got %s", string(once))
	}
	twice := InjectStudioSkinMeta(once, true, "crimson-ops")
	if bytes.Count(twice, []byte("azam-default-skin")) != 1 {
		t.Fatalf("expected single meta tag, got %s", string(twice))
	}
	// Replace with a different skin
	replaced := InjectStudioSkinMeta(once, true, "violet-cyber")
	if !bytes.Contains(replaced, []byte(`content="violet-cyber"`)) || bytes.Contains(replaced, []byte(`crimson-ops`)) {
		t.Fatalf("expected replaced meta tag, got %s", string(replaced))
	}
	// Clear to stock -> strip meta tag completely from <head>, leave <body> string literal untouched
	withBody := []byte(`<html><head><meta name="azam-default-skin" content="violet-cyber"><title>Login</title></head><body><script>var x='<meta name="azam-default-skin" content="keep-me">';</script></body></html>`)
	cleared := InjectStudioSkinMeta(withBody, true, "")
	if bytes.Contains(cleared[:bytes.Index(cleared, []byte("</head>"))], []byte("azam-default-skin")) {
		t.Fatalf("expected meta tag removed from <head> on clear, got %s", string(cleared))
	}
	if !bytes.Contains(cleared, []byte(`keep-me`)) {
		t.Fatalf("expected <body> script literal left untouched, got %s", string(cleared))
	}
	// All 7 distinct Studio skins must be accepted and injected cleanly
	for _, id := range []string{
		"obsidian-linear", "cobalt-synth", "oled-steel",
		"violet-cyber", "crimson-ops", "amber-forge", "acid-matrix",
	} {
		if !ValidStudioSkin(id) {
			t.Fatalf("expected valid studio skin %q", id)
		}
		inj := InjectStudioSkinMeta(orig, true, id)
		if !bytes.Contains(inj, []byte(`content="`+id+`"`)) {
			t.Fatalf("expected meta content=%q, got %s", id, string(inj))
		}
	}
	// Reject invalid skin values cleanly (including retired emerald-matrix and upstream built-in titanium-oled)
	for _, bad := range []string{`<script>alert(1)</script>`, "emerald-matrix", "titanium-oled", "light"} {
		if ValidStudioSkin(bad) {
			t.Fatalf("expected invalid skin %q rejected", bad)
		}
	}
	// Path matching: /login/ and /console/captures.html receive skin meta, not loader
	if !isStudioSkinHTMLPath("/login/") || isInjectableHTMLPath("/login/") {
		t.Fatal("expected /login/ to receive skin meta only")
	}
	if !isStudioSkinHTMLPath("/console/captures.html") {
		t.Fatal("expected /console/captures.html to receive skin meta")
	}
}

func TestInjectLoginPrefsMeta(t *testing.T) {
	orig := []byte(`<html><head><title>Login</title><script src="/assets-common/js/pnetlab-azam-skins.js"></script></head><body><script>var x='<meta name="azam-login-layout" content="keep-me">';</script></body></html>`)
	// Default normalization on invalid values -> wide-centered + static
	got := InjectLoginPrefsMeta(orig, "bogus", "bogus")
	if !bytes.Contains(got, []byte(`<meta name="azam-login-layout" content="wide-centered">`)) {
		t.Fatalf("expected wide-centered default, got %s", string(got))
	}
	if !bytes.Contains(got, []byte(`<meta name="azam-login-halo" content="static">`)) {
		t.Fatalf("expected static halo default, got %s", string(got))
	}
	// Replace cleanly + idempotent + leaves <body> untouched
	replaced := InjectLoginPrefsMeta(got, "split-hero", "spin")
	if bytes.Count(replaced, []byte("azam-login-layout")) != 2 { // 1 in <head>, 1 in <body> script literal
		t.Fatalf("expected single head meta + body literal intact, got %s", string(replaced))
	}
	head := replaced[:bytes.Index(replaced, []byte("</head>"))]
	if !bytes.Contains(head, []byte(`content="split-hero"`)) || !bytes.Contains(head, []byte(`content="spin"`)) {
		t.Fatalf("expected replaced head metas, got %s", string(head))
	}
	if bytes.Index(head, []byte("azam-login-layout")) > bytes.Index(head, []byte("pnetlab-azam-skins.js")) {
		t.Fatal("expected login meta before pnetlab-azam-skins.js")
	}
	if !bytes.Contains(replaced, []byte("keep-me")) {
		t.Fatal("expected body literal untouched")
	}
	// SetStudioSkin preserves login prefs
	h := &Handler{}
	h.SetStudioPrefs(true, "acid-matrix", "split-hero", "spin")
	h.SetStudioSkin(true, "obsidian-linear")
	exp, sk, lay, ha := h.StudioPrefs()
	if !exp || sk != "obsidian-linear" || lay != "split-hero" || ha != "spin" {
		t.Fatalf("SetStudioSkin failed to preserve prefs: %v %q %q %q", exp, sk, lay, ha)
	}
}

func TestEnrichAuthPayloadLocksHTML5(t *testing.T) {
	ps := auth.NewClient("", filepath.Join(t.TempDir(), "policy.json")).Policies
	if err := ps.SetPolicy("role", "editor", auth.ConsolePolicyEntry{Default: auth.ModeNative}, "admin"); err != nil {
		t.Fatalf("SetPolicy role failed: %v", err)
	}
	in := []byte(`{"code":200,"data":{"username":"labuser","role":"editor","html5":1}}`)
	out := EnrichAuthPayload(in, ps)
	var doc map[string]any
	if err := json.Unmarshal(out, &doc); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	data := doc["data"].(map[string]any)
	if int(data["html5"].(float64)) != 0 {
		t.Fatalf("expected forced native html5=0, got %v", data["html5"])
	}
}

func TestWebSocketSpliceRoundTrip(t *testing.T) {
	upLn, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer upLn.Close()

	go func() {
		conn, err := upLn.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		buf := make([]byte, 512)
		_, _ = conn.Read(buf)
		_, _ = io.WriteString(conn, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\nPING")
		n, _ := conn.Read(buf)
		if n > 0 {
			_, _ = conn.Write(buf[:n])
		}
	}()

	prx, err := New("http://"+upLn.Addr().String(), nil)
	if err != nil {
		t.Fatal(err)
	}
	front := httptest.NewServer(prx)
	defer front.Close()

	rawConn, err := net.Dial("tcp", strings.TrimPrefix(front.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	defer rawConn.Close()

	_, _ = io.WriteString(rawConn, "GET /telnet/ HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
	resp := make([]byte, 512)
	n, err := rawConn.Read(resp)
	if err != nil || !strings.Contains(string(resp[:n]), "101 Switching Protocols") {
		t.Fatalf("expected 101 upgrade, got %q err=%v", string(resp[:n]), err)
	}
	_, _ = io.WriteString(rawConn, "HELLO")
	n2, _ := rawConn.Read(resp)
	if !strings.Contains(string(resp[:n2]), "HELLO") {
		t.Fatalf("expected echoed WS payload, got %q", string(resp[:n2]))
	}
}

func TestReverseProxyPreservesForwardedHost(t *testing.T) {
	var seenHost, seenXFH string
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenHost = r.Host
		seenXFH = r.Header.Get("X-Forwarded-Host")
		w.WriteHeader(http.StatusOK)
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodGet, "https://192.168.1.23/api/labs/session/nodes", nil)
	req.Host = "192.168.1.23"
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("unexpected status: %d", rec.Code)
	}
	if seenHost != "192.168.1.23" || seenXFH != "192.168.1.23" {
		t.Fatalf("expected upstream Host and X-Forwarded-Host 192.168.1.23, got Host=%q X-Forwarded-Host=%q", seenHost, seenXFH)
	}
}

func TestIsInjectableHTMLPath(t *testing.T) {
	for _, yes := range []string{
		"/", "/index.html", "/main", "/main/", "/main/index.html", "/main/workspace",
		"/lab", "/lab/", "/lab/topology", "/lab/topology/", "/lab/view",
		"/themes/default/", "/themes/default/index.html", "/themes/custom/",
		"/console", "/console/", "/console/console.html",
	} {
		if !isInjectableHTMLPath(yes) {
			t.Fatalf("expected %q to be injectable", yes)
		}
	}
	for _, no := range []string{
		"/api/labs", "/lab/api.php", "/themes/default/css/style.css", "/ext/loader.js",
		"/console/http/index.html", "/console/captures.html", "/status/api.php", "/images/logo.png",
	} {
		if isInjectableHTMLPath(no) {
			t.Fatalf("expected %q NOT to be injectable", no)
		}
	}
}

func TestProxyInjectsLabTopologyAndStripsConditionalHeaders(t *testing.T) {
	var seenIMS, seenINM string
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenIMS = r.Header.Get("If-Modified-Since")
		seenINM = r.Header.Get("If-None-Match")
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("ETag", `"stale"`)
		_, _ = io.WriteString(w, "<html><body><div id='pnq-lab-page'></div></body></html>")
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest(http.MethodGet, "https://192.168.1.23/lab/topology", nil)
	req.Header.Set("If-Modified-Since", "Thu, 01 Jan 2099 00:00:00 GMT")
	req.Header.Set("If-None-Match", `"stale"`)
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("unexpected status: %d", rec.Code)
	}
	if seenIMS != "" || seenINM != "" {
		t.Fatalf("expected conditional headers stripped, got IMS=%q INM=%q", seenIMS, seenINM)
	}
	if !strings.Contains(rec.Header().Get("Cache-Control"), "no-store") {
		t.Fatalf("expected Cache-Control no-store, got %q", rec.Header().Get("Cache-Control"))
	}
	if !strings.Contains(rec.Body.String(), LoaderTag) {
		t.Fatalf("expected LoaderTag injected on /lab/topology, got %q", rec.Body.String())
	}
}

func TestProxySingleflightCoalescesReadPolls(t *testing.T) {
	var hits atomic.Int32
	gate := make(chan struct{})
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		<-gate
		w.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(w, `{"code":200,"status":"success"}`)
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}

	var wg sync.WaitGroup
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodGet, "https://localhost/api/labs/session/linkstats", nil)
			req.Header.Set("Cookie", "pnetlab_session=abc")
			rec := httptest.NewRecorder()
			prx.ServeHTTP(rec, req)
			if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"success"`) {
				t.Errorf("unexpected response: code=%d body=%q", rec.Code, rec.Body.String())
			}
		}()
	}
	time.Sleep(40 * time.Millisecond)
	close(gate)
	wg.Wait()
	if hits.Load() != 1 {
		t.Fatalf("expected singleflight to coalesce 4 simultaneous polls into 1 upstream call, got %d", hits.Load())
	}
}

func TestProxyNodeEditSyncHookAndWriteSerialization(t *testing.T) {
	var inFlight, maxConcurrent atomic.Int32
	var events []string
	var evMu sync.Mutex
	record := func(ev string) {
		evMu.Lock()
		events = append(events, ev)
		evMu.Unlock()
	}

	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/labs/session/info" {
			w.WriteHeader(http.StatusOK)
			_, _ = io.WriteString(w, `{"code":200,"data":{"path":"/Folder/demo.unl"}}`)
			return
		}
		cur := inFlight.Add(1)
		for {
			prev := maxConcurrent.Load()
			if cur <= prev || maxConcurrent.CompareAndSwap(prev, cur) {
				break
			}
		}
		time.Sleep(25 * time.Millisecond)
		inFlight.Add(-1)
		w.WriteHeader(http.StatusOK)
		_, _ = io.WriteString(w, `{"code":200}`)
	}))
	defer up.Close()

	prx, err := New(up.URL, auth.NewClient(up.URL, ""))
	if err != nil {
		t.Fatal(err)
	}
	var syncedPaths []string
	prx.Hooks.OnNodeEditSync = func(targetPath string) {
		evMu.Lock()
		syncedPaths = append(syncedPaths, targetPath)
		evMu.Unlock()
		record("sync-hook-done")
	}
	teardownDone := make(chan struct{}, 1)
	prx.Hooks.OnLabTeardown = func() {
		record("teardown-hook-done")
		select {
		case teardownDone <- struct{}{}:
		default:
		}
	}

	// Sequential write serialization check + synchronous hook before returning to caller
	var wg sync.WaitGroup
	for _, p := range []string{"/api/labs/session/nodes/edit", "/api/labs/session/nodes/edit"} {
		wg.Add(1)
		go func(path string) {
			defer wg.Done()
			req := httptest.NewRequest(http.MethodPost, "https://localhost"+path, strings.NewReader(`{}`))
			req.Header.Set("Cookie", "pnetlab_session=lab1")
			rec := httptest.NewRecorder()
			prx.ServeHTTP(rec, req)
			record("http-returned")
		}(p)
	}
	wg.Wait()
	if maxConcurrent.Load() != 1 {
		t.Fatalf("expected session writes serialized to concurrency 1, got %d", maxConcurrent.Load())
	}
	if len(events) < 4 || events[0] != "sync-hook-done" || events[1] != "http-returned" {
		t.Fatalf("expected sync hook before HTTP return, got %v", events)
	}
	if len(syncedPaths) != 2 || syncedPaths[0] != "/opt/unetlab/labs/Folder/demo.unl" || syncedPaths[1] != "/opt/unetlab/labs/Folder/demo.unl" {
		t.Fatalf("expected targeted lab path passed to OnNodeEditSync, got %v", syncedPaths)
	}

	// Teardown trigger check
	reqStop := httptest.NewRequest(http.MethodPost, "https://localhost/api/labs/session/nodes/stop", strings.NewReader(`{}`))
	recStop := httptest.NewRecorder()
	prx.ServeHTTP(recStop, reqStop)
	select {
	case <-teardownDone:
	case <-time.After(1 * time.Second):
		t.Fatal("expected async teardown hook on nodes/stop")
	}
}

func TestResolveLabUNLPath(t *testing.T) {
	cases := []struct {
		name string
		sess *auth.LabSession
		want string
	}{
		{"nil session", nil, ""},
		{"empty session", &auth.LabSession{}, ""},
		{"relative unl path", &auth.LabSession{Path: "/Folder/demo.unl"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"dir plus filename", &auth.LabSession{Path: "/Folder", Filename: "demo.unl"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"dir plus bare filename", &auth.LabSession{Path: "Folder", Filename: "demo"}, "/opt/unetlab/labs/Folder/demo.unl"},
		{"filename only", &auth.LabSession{Filename: "demo.unl"}, "/opt/unetlab/labs/demo.unl"},
		{"absolute under labs", &auth.LabSession{Path: "/opt/unetlab/labs/A/B.unl"}, "/opt/unetlab/labs/A/B.unl"},
		{"traversal rejected", &auth.LabSession{Path: "../../etc/passwd.unl"}, ""},
		{"mid traversal rejected", &auth.LabSession{Path: "/A/../B.unl"}, ""},
		{"backslash rejected", &auth.LabSession{Path: `/Folder\demo.unl`}, ""},
		{"non unl rejected", &auth.LabSession{Path: "/Folder/notlab.txt"}, ""},
	}
	for _, tc := range cases {
		if got := resolveLabUNLPath(tc.sess); got != tc.want {
			t.Errorf("%s: resolveLabUNLPath(%+v) = %q, want %q", tc.name, tc.sess, got, tc.want)
		}
	}
}

func TestProxyPATv2GateAndMCPIntercept(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/mcp/" {
			http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
			return
		}
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer up.Close()

	dir := t.TempDir()
	ps, err := pat.NewStore(dir)
	if err != nil {
		t.Fatalf("pat.NewStore: %v", err)
	}
	_, roTok, err := ps.Create("bob", "1", 2, false, pat.CreateRequest{Name: "ro", Preset: "read-only", ExpiresDays: 7})
	if err != nil {
		t.Fatalf("create ro PAT: %v", err)
	}
	ac := auth.NewClient(up.URL, "")
	ac.PATs = ps
	prx, err := New(up.URL, ac)
	if err != nil {
		t.Fatalf("proxy.New: %v", err)
	}
	prx.PATs = ps
	prx.Wireless = wirelessctl.NewStore(dir, snoop.NewStore())

	// Invalid PAT rejected with 401.
	badReq := httptest.NewRequest(http.MethodGet, "https://localhost/api/labs", nil)
	badReq.Header.Set("Authorization", "Bearer pnl_pat_bad00000_invalid")
	badRec := httptest.NewRecorder()
	prx.ServeHTTP(badRec, badReq)
	if badRec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 for bad PAT, got %d", badRec.Code)
	}

	// Read-only PAT blocked on legacy DELETE with 403.
	delReq := httptest.NewRequest(http.MethodDelete, "https://localhost/api/labs/session/nodes/1", nil)
	delReq.Header.Set("Authorization", "Bearer "+roTok)
	delRec := httptest.NewRecorder()
	prx.ServeHTTP(delRec, delReq)
	if delRec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for RO PAT DELETE, got %d %s", delRec.Code, delRec.Body.String())
	}

	// MCP tools/list returns all 11 wireless_* tools even when upstream returns 405.
	mcpList := httptest.NewRequest(http.MethodPost, "https://localhost/mcp/", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}`))
	mcpRec := httptest.NewRecorder()
	prx.ServeHTTP(mcpRec, mcpList)
	if mcpRec.Code != http.StatusOK || !strings.Contains(mcpRec.Body.String(), "wireless_replay_scenario") {
		t.Fatalf("MCP tools/list failed: %d %s", mcpRec.Code, mcpRec.Body.String())
	}

	// MCP tools/call invokes wireless_get_model directly.
	mcpCall := httptest.NewRequest(http.MethodPost, "https://localhost/mcp/", strings.NewReader(`{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"wireless_get_model","arguments":{"session_id":"1"}}}`))
	callRec := httptest.NewRecorder()
	prx.ServeHTTP(callRec, mcpCall)
	if callRec.Code != http.StatusOK || !strings.Contains(callRec.Body.String(), "channel_width_mhz") {
		t.Fatalf("MCP tools/call failed: %d %s", callRec.Code, callRec.Body.String())
	}
}

func TestProxyMCPMergeWithUpstream5701(t *testing.T) {
	var seenAuth, seenSess string
	mcpSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seenAuth = r.Header.Get("Authorization")
		seenSess = r.Header.Get("Mcp-Session-Id")
		if r.Method == http.MethodGet {
			w.Header().Set("Content-Type", "text/event-stream")
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write([]byte("event: ping\ndata: {}\n\n"))
			return
		}
		if r.Header.Get("Authorization") == "Bearer bad-token" {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		body, _ := io.ReadAll(r.Body)
		if strings.Contains(string(body), `"tools/list"`) {
			if strings.Contains(r.Header.Get("Accept"), "sse-mode") {
				w.Header().Set("Content-Type", "text/event-stream")
				w.Header().Set("Mcp-Session-Id", "sess-sse")
				_, _ = w.Write([]byte("event: message\ndata: {\"jsonrpc\":\"2.0\",\"id\":10,\"result\":{\"tools\":[{\"name\":\"console_send\",\"description\":\"native\"}]}}\n\n"))
				return
			}
			w.Header().Set("Content-Type", "application/json")
			w.Header().Set("Mcp-Session-Id", "sess-json")
			_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"console_send","description":"native"}]}}`))
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"native-ok"}]}}`))
	}))
	defer mcpSrv.Close()

	webd := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "not found", http.StatusNotFound)
	}))
	defer webd.Close()

	prx, err := New(webd.URL, nil)
	if err != nil {
		t.Fatalf("proxy.New: %v", err)
	}
	prx.Wireless = wirelessctl.NewStore(t.TempDir(), snoop.NewStore())
	if err := prx.SetMCPUpstream(mcpSrv.URL); err != nil {
		t.Fatalf("SetMCPUpstream: %v", err)
	}

	// 1. JSON tools/list merges native console_send + wireless_* tools and preserves headers.
	req := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}`))
	req.Header.Set("Authorization", "Bearer native-mcp-token")
	req.Header.Set("Mcp-Session-Id", "sess-in")
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("JSON merge status=%d body=%s", rec.Code, rec.Body.String())
	}
	if seenAuth != "Bearer native-mcp-token" || seenSess != "sess-in" {
		t.Fatalf("headers not forwarded: auth=%q sess=%q", seenAuth, seenSess)
	}
	if rec.Header().Get("Mcp-Session-Id") != "sess-json" {
		t.Fatalf("expected Mcp-Session-Id sess-json, got %q", rec.Header().Get("Mcp-Session-Id"))
	}
	if !strings.Contains(rec.Body.String(), "console_send") || !strings.Contains(rec.Body.String(), "wireless_replay_scenario") {
		t.Fatalf("expected merged native + wireless tools, got %s", rec.Body.String())
	}

	// 2. SSE text/event-stream tools/list merges cleanly.
	sseReq := httptest.NewRequest(http.MethodPost, "https://localhost/mcp/", strings.NewReader(`{"jsonrpc":"2.0","id":10,"method":"tools/list","params":{}}`))
	sseReq.Header.Set("Accept", "application/json, text/event-stream, sse-mode")
	sseRec := httptest.NewRecorder()
	prx.ServeHTTP(sseRec, sseReq)
	if sseRec.Code != http.StatusOK || !strings.Contains(sseRec.Body.String(), "console_send") || !strings.Contains(sseRec.Body.String(), "wireless_get_model") {
		t.Fatalf("SSE merge failed: %d %s", sseRec.Code, sseRec.Body.String())
	}

	// 3. Non-wireless tools/call forwards to upstream 5701/mcp.
	natCall := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"console_send","arguments":{}}}`))
	natRec := httptest.NewRecorder()
	prx.ServeHTTP(natRec, natCall)
	if natRec.Code != http.StatusOK || !strings.Contains(natRec.Body.String(), "native-ok") {
		t.Fatalf("native tools/call failed: %d %s", natRec.Code, natRec.Body.String())
	}

	// 3b. wireless_* tools/call requires valid Bearer auth against upstream 5701/mcp.
	wlNoAuth := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":31,"method":"tools/call","params":{"name":"wireless_get_model","arguments":{"session_id":"1"}}}`))
	wlNoAuthRec := httptest.NewRecorder()
	prx.ServeHTTP(wlNoAuthRec, wlNoAuth)
	if wlNoAuthRec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 for unauthenticated wireless tools/call, got %d %s", wlNoAuthRec.Code, wlNoAuthRec.Body.String())
	}
	wlBadAuth := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":32,"method":"tools/call","params":{"name":"wireless_get_model","arguments":{"session_id":"1"}}}`))
	wlBadAuth.Header.Set("Authorization", "Bearer bad-token")
	wlBadAuthRec := httptest.NewRecorder()
	prx.ServeHTTP(wlBadAuthRec, wlBadAuth)
	if wlBadAuthRec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 for invalid-token wireless tools/call, got %d %s", wlBadAuthRec.Code, wlBadAuthRec.Body.String())
	}
	wlOk := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":33,"method":"tools/call","params":{"name":"wireless_get_model","arguments":{"session_id":"1"}}}`))
	wlOk.Header.Set("Authorization", "Bearer native-mcp-token")
	wlOkRec := httptest.NewRecorder()
	prx.ServeHTTP(wlOkRec, wlOk)
	if wlOkRec.Code != http.StatusOK || !strings.Contains(wlOkRec.Body.String(), "channel_width_mhz") {
		t.Fatalf("expected 200 for authorized wireless tools/call, got %d %s", wlOkRec.Code, wlOkRec.Body.String())
	}

	// 4. 401 from upstream 5701/mcp is passed through (never bypassed).
	unauthReq := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":4,"method":"tools/list","params":{}}`))
	unauthReq.Header.Set("Authorization", "Bearer bad-token")
	unauthRec := httptest.NewRecorder()
	prx.ServeHTTP(unauthRec, unauthReq)
	if unauthRec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 pass-through, got %d", unauthRec.Code)
	}

	// 5. GET SSE stream forwards cleanly.
	getReq := httptest.NewRequest(http.MethodGet, "https://localhost/mcp", nil)
	getRec := httptest.NewRecorder()
	prx.ServeHTTP(getRec, getReq)
	if getRec.Code != http.StatusOK || !strings.Contains(getRec.Body.String(), "event: ping") {
		t.Fatalf("GET SSE forward failed: %d %s", getRec.Code, getRec.Body.String())
	}

	// 6. Unreachable upstream falls back to wireless tools on tools/list, 502 on native tools/call.
	mcpSrv.Close()
	fbList := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":5,"method":"tools/list","params":{}}`))
	fbListRec := httptest.NewRecorder()
	prx.ServeHTTP(fbListRec, fbList)
	if fbListRec.Code != http.StatusOK || !strings.Contains(fbListRec.Body.String(), "wireless_replay_scenario") {
		t.Fatalf("unreachable fallback tools/list failed: %d %s", fbListRec.Code, fbListRec.Body.String())
	}
	fbCall := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"console_send","arguments":{}}}`))
	fbCallRec := httptest.NewRecorder()
	prx.ServeHTTP(fbCallRec, fbCall)
	if fbCallRec.Code != http.StatusBadGateway {
		t.Fatalf("expected 502 when upstream down for native call, got %d", fbCallRec.Code)
	}
}

func TestProxyMCPPATv2BridgeAndReadOnlyWirelessFilter(t *testing.T) {
	dir := t.TempDir()
	ps, err := pat.NewStore(dir)
	if err != nil {
		t.Fatalf("pat.NewStore: %v", err)
	}
	_, patMCP, err := ps.Create("admin", "0", 0, true, pat.CreateRequest{Name: "agent", Preset: "mcp-agent", ExpiresDays: 1})
	if err != nil {
		t.Fatalf("Create mcp-agent PAT: %v", err)
	}
	_, patRO, err := ps.Create("bob", "1", 2, false, pat.CreateRequest{Name: "ro", Preset: "read-only", ExpiresDays: 1})
	if err != nil {
		t.Fatalf("Create read-only PAT: %v", err)
	}
	roRaw := "native-ro-tok"
	roSum := sha256.Sum256([]byte(roRaw))
	cfgPath := filepath.Join(dir, "ai-config.json")
	cfgBody := `{"mcp":{"bridge_secret":"sec-123","tokens":[{"hash":"` + hex.EncodeToString(roSum[:]) + `","pod":2,"level":"read"}]}}`
	if err := os.WriteFile(cfgPath, []byte(cfgBody), 0o600); err != nil {
		t.Fatal(err)
	}

	var gotSecret, gotPod, gotLevel, gotAuth string
	mcpSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotSecret = r.Header.Get("X-PNET-MCP-Bridge-Secret")
		gotPod = r.Header.Get("X-PNET-MCP-Pod")
		gotLevel = r.Header.Get("X-PNET-MCP-Level")
		gotAuth = r.Header.Get("Authorization")
		if gotSecret != "sec-123" && gotAuth != "Bearer "+roRaw {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"jsonrpc":"2.0","id":1,"result":{"tools":[{"name":"console_send","description":"native"}]}}`))
	}))
	defer mcpSrv.Close()
	webd := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "not found", http.StatusNotFound)
	}))
	defer webd.Close()

	prx, err := New(webd.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	prx.PATs = ps
	prx.Wireless = wirelessctl.NewStore(t.TempDir(), snoop.NewStore())
	prx.mcpConfigPath = cfgPath
	if err := prx.SetMCPUpstream(mcpSrv.URL); err != nil {
		t.Fatal(err)
	}

	// 1. Spoofed client bridge headers must be stripped on unauthenticated request.
	spoof := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}`))
	spoof.Header.Set("X-PNET-MCP-Bridge-Secret", "sec-123")
	spoof.Header.Set("X-PNET-MCP-Pod", "0")
	spoof.Header.Set("X-PNET-MCP-Level", "console")
	spoofRec := httptest.NewRecorder()
	prx.ServeHTTP(spoofRec, spoof)
	if spoofRec.Code != http.StatusUnauthorized || gotSecret != "" {
		t.Fatalf("expected spoofed bridge headers stripped & 401, got code=%d secret=%q", spoofRec.Code, gotSecret)
	}

	// 2. PAT v2 mcp-agent gets bridge auth headers (level=console) and all 11 wireless tools.
	req := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}`))
	req.Header.Set("Authorization", "Bearer "+patMCP)
	rec := httptest.NewRecorder()
	prx.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK || gotSecret != "sec-123" || gotPod != "0" || gotLevel != "console" || gotAuth != "" {
		t.Fatalf("PAT bridge failed: code=%d sec=%q pod=%q lv=%q auth=%q body=%s", rec.Code, gotSecret, gotPod, gotLevel, gotAuth, rec.Body.String())
	}
	if !strings.Contains(rec.Body.String(), "wireless_set_model") || !strings.Contains(rec.Body.String(), "wireless_get_model") {
		t.Fatalf("expected full wireless tools for mcp-agent, got %s", rec.Body.String())
	}

	// 3. PAT v2 read-only cannot invoke mutating wireless_set_model (403).
	roMut := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"wireless_set_model","arguments":{"session_id":"1","model":{}}}}`))
	roMut.Header.Set("Authorization", "Bearer "+patRO)
	roMutRec := httptest.NewRecorder()
	prx.ServeHTTP(roMutRec, roMut)
	if roMutRec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for read-only PAT calling wireless_set_model, got %d %s", roMutRec.Code, roMutRec.Body.String())
	}

	// 4. Native read-level token sees only the 5 read-only wireless tools & gets 403 on wireless_set_model.
	natList := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":3,"method":"tools/list","params":{}}`))
	natList.Header.Set("Authorization", "Bearer "+roRaw)
	natListRec := httptest.NewRecorder()
	prx.ServeHTTP(natListRec, natList)
	if natListRec.Code != http.StatusOK || !strings.Contains(natListRec.Body.String(), "wireless_get_model") || strings.Contains(natListRec.Body.String(), "wireless_set_model") {
		t.Fatalf("expected only read-only wireless tools for native read token, got %d %s", natListRec.Code, natListRec.Body.String())
	}
	natMut := httptest.NewRequest(http.MethodPost, "https://localhost/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"wireless_set_model","arguments":{"session_id":"1","model":{}}}}`))
	natMut.Header.Set("Authorization", "Bearer "+roRaw)
	natMutRec := httptest.NewRecorder()
	prx.ServeHTTP(natMutRec, natMut)
	if natMutRec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for native read token calling wireless_set_model, got %d %s", natMutRec.Code, natMutRec.Body.String())
	}
}

func TestProxyInjectsLoginPrefsMetaOnMainAndLogin(t *testing.T) {
	up := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		_, _ = io.WriteString(w, `<html><head><title>PNetLab</title></head><body><div>OK</div></body></html>`)
	}))
	defer up.Close()

	prx, err := New(up.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	prx.SetStudioPrefs(true, "obsidian-linear", "split-hero", "spin")

	for _, p := range []string{"/login/", "/main", "/main/"} {
		req := httptest.NewRequest(http.MethodGet, "https://192.168.1.23"+p, nil)
		rec := httptest.NewRecorder()
		prx.ServeHTTP(rec, req)
		if rec.Code != http.StatusOK {
			t.Fatalf("%s: status=%d", p, rec.Code)
		}
		body := rec.Body.String()
		if !strings.Contains(body, `<meta name="azam-login-layout" content="split-hero">`) {
			t.Fatalf("%s: missing azam-login-layout meta: %s", p, body)
		}
		if !strings.Contains(body, `<meta name="azam-login-halo" content="spin">`) {
			t.Fatalf("%s: missing azam-login-halo meta: %s", p, body)
		}
	}
}

func TestWebSocketSpliceHalfCloseStallDoesNotHang(t *testing.T) {
	origGrace := wsHalfCloseGrace
	wsHalfCloseGrace = 60 * time.Millisecond
	defer func() { wsHalfCloseGrace = origGrace }()

	upLn, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer upLn.Close()

	go func() {
		conn, err := upLn.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		buf := make([]byte, 512)
		_, _ = conn.Read(buf)
		_, _ = io.WriteString(conn, "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
		// Upstream immediately closes after upgrade, while client stays open and silent.
	}()

	prx, err := New("http://"+upLn.Addr().String(), nil)
	if err != nil {
		t.Fatal(err)
	}
	front := httptest.NewServer(prx)
	defer front.Close()

	rawConn, err := net.Dial("tcp", strings.TrimPrefix(front.URL, "http://"))
	if err != nil {
		t.Fatal(err)
	}
	defer rawConn.Close()

	_, _ = io.WriteString(rawConn, "GET /telnet/ HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\n")
	resp := make([]byte, 512)
	_, err = rawConn.Read(resp)
	if err != nil {
		t.Fatalf("read upgrade: %v", err)
	}
	// Hold rawConn open without closing write side; server's spliceWebSocket must still tear down after grace.
	_ = rawConn.SetReadDeadline(time.Now().Add(2 * time.Second))
	drain := make([]byte, 64)
	_, rerr := rawConn.Read(drain)
	if rerr == nil {
		t.Fatal("expected EOF/close after half-close grace")
	}
}
