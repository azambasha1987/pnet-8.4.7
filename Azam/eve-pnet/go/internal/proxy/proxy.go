package proxy

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"hash/fnv"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/mcpext"
	"eve-pnet/internal/pat"
	"eve-pnet/internal/pcapctl"
	"eve-pnet/internal/wirelessctl"
)

const LoaderTag = `<script type="module" src="/ext/loader.js?v=evepnet201"></script>`

var (
	studioSkinMetaRe  = regexp.MustCompile(`(?is)<meta\s+name=["']azam-default-skin["'][^>]*>\s*`)
	loginLayoutMetaRe = regexp.MustCompile(`(?is)<meta\s+name=["']azam-login-layout["'][^>]*>\s*`)
	loginHaloMetaRe   = regexp.MustCompile(`(?is)<meta\s+name=["']azam-login-halo["'][^>]*>\s*`)
	headOpenRe        = regexp.MustCompile(`(?is)<head\b[^>]*>`)
	validStudioSkins  = map[string]bool{
		"obsidian-linear": true,
		"cobalt-synth":    true,
		"oled-steel":      true,
		"violet-cyber":    true,
		"crimson-ops":     true,
		"amber-forge":     true,
		"acid-matrix":     true,
	}
	validLoginLayouts = map[string]bool{
		"wide-centered": true,
		"split-hero":    true,
		"classic":       true,
	}
	validLoginHalos = map[string]bool{
		"static": true,
		"spin":   true,
	}
)

const (
	DefaultLoginLayout = "wide-centered"
	DefaultLoginHalo   = "static"
)

type studioSkinState struct {
	explicit    bool
	skin        string
	loginLayout string
	loginHalo   string
}

// ValidStudioSkin returns true if s is one of the supported Azam Studio skin IDs.
func ValidStudioSkin(s string) bool {
	return validStudioSkins[s]
}

// ValidLoginLayout returns true if s is one of the supported /login/ layout IDs.
func ValidLoginLayout(s string) bool {
	return validLoginLayouts[s]
}

// ValidLoginHalo returns true if s is one of the supported /login/ portrait halo modes.
func ValidLoginHalo(s string) bool {
	return validLoginHalos[s]
}

// NormalizeLoginLayout returns s when valid, else DefaultLoginLayout ("wide-centered").
func NormalizeLoginLayout(s string) string {
	s = strings.TrimSpace(s)
	if validLoginLayouts[s] {
		return s
	}
	return DefaultLoginLayout
}

// NormalizeLoginHalo returns s when valid, else DefaultLoginHalo ("static").
func NormalizeLoginHalo(s string) string {
	s = strings.TrimSpace(s)
	if validLoginHalos[s] {
		return s
	}
	return DefaultLoginHalo
}

var copyBufPool = sync.Pool{
	New: func() any {
		b := make([]byte, 32*1024)
		return &b
	},
}

// LifecycleHooks allows pnet-extd to reconcile Bugs 17 & 22 synchronously/immediately
// without binary-patching webd/execd concurrency paths.
type LifecycleHooks struct {
	OnNodeEditSync func(targetPath string)
	OnLabTeardown  func()
}

type flightCall struct {
	wg     sync.WaitGroup
	status int
	hdr    http.Header
	body   []byte
}

type memResponseWriter struct {
	hdr    http.Header
	status int
	buf    bytes.Buffer
}

func newMemResponseWriter() *memResponseWriter {
	return &memResponseWriter{
		hdr:    make(http.Header),
		status: http.StatusOK,
	}
}

func (m *memResponseWriter) Header() http.Header { return m.hdr }
func (m *memResponseWriter) WriteHeader(code int) {
	if code > 0 {
		m.status = code
	}
}
func (m *memResponseWriter) Write(p []byte) (int, error) { return m.buf.Write(p) }

// Handler wraps httputil.ReverseProxy to 127.0.0.1:8024 with:
// 1. Raw net.Conn bidirectional WebSocket splicing (zero Go frame parsing overhead).
// 2. In-memory HTML <script type="module" src="/ext/loader.js"> injection (zero disk edits).
// 3. GAP-02 forced console policy enforcement on /api/auth, /users/api.php, /console/.
// 4. Per-session write lock serialization, polling singleflight, and Bug 17/22 hooks.
type Handler struct {
	upstreamURL    *url.URL
	upstreamAddr   string
	mcpUpstreamURL string
	mcpClient      *http.Client
	mcpConfigPath  string
	mcpCfgMu       sync.Mutex
	mcpCfgModTime  time.Time
	mcpCfgSize     int64
	mcpCfgBridge   string
	mcpCfgTokens   []mcpNativeToken
	rp             *httputil.ReverseProxy
	authClient     *auth.Client
	PATs           *pat.Store
	Wireless       *wirelessctl.Store
	PCAP           *pcapctl.Manager
	Hooks          LifecycleHooks
	writeLocks     [64]sync.Mutex
	sfMu           sync.Mutex
	sfInFlight     map[string]*flightCall
	teardownBusy   atomic.Bool
	teardownMore   atomic.Bool
	studioSkin     atomic.Value
}

// SetMCPUpstream configures the upstream native PNETLab 8.4.7 MCP endpoint
// (default http://127.0.0.1:5701/mcp) so /mcp and /mcp/ proxy and merge
// wireless_* tools with native MCP tools over JSON or SSE streamable HTTP.
func (h *Handler) SetMCPUpstream(raw string) error {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		h.mcpUpstreamURL = ""
		h.mcpClient = nil
		return nil
	}
	u, err := url.Parse(trimmed)
	if err != nil {
		return err
	}
	if (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return &url.Error{Op: "parse", URL: trimmed, Err: errInvalidMCPScheme}
	}
	h.mcpUpstreamURL = u.String()
	h.mcpClient = &http.Client{
		Transport: &http.Transport{
			Proxy:                 http.ProxyFromEnvironment,
			MaxIdleConns:          16,
			MaxIdleConnsPerHost:   8,
			IdleConnTimeout:       60 * time.Second,
			ResponseHeaderTimeout: 15 * time.Second,
		},
	}
	return nil
}

var errInvalidMCPScheme = &mcpConfigError{"MCP upstream URL must use http or https with a host"}

type mcpConfigError struct{ msg string }

func (e *mcpConfigError) Error() string { return e.msg }

// SetStudioSkin updates the in-memory server-authoritative Azam Studio skin while preserving login layout/halo.
func (h *Handler) SetStudioSkin(explicit bool, skin string) {
	_, _, layout, halo := h.StudioPrefs()
	h.SetStudioPrefs(explicit, skin, layout, halo)
}

// SetStudioPrefs updates the in-memory server-authoritative Studio skin and /login/ layout/halo prefs.
func (h *Handler) SetStudioPrefs(explicit bool, skin, loginLayout, loginHalo string) {
	s := strings.TrimSpace(skin)
	if !ValidStudioSkin(s) {
		s = ""
	}
	h.studioSkin.Store(studioSkinState{
		explicit:    explicit,
		skin:        s,
		loginLayout: NormalizeLoginLayout(loginLayout),
		loginHalo:   NormalizeLoginHalo(loginHalo),
	})
}

// StudioSkin returns the current server-authoritative studio skin state.
func (h *Handler) StudioSkin() (bool, string) {
	explicit, skin, _, _ := h.StudioPrefs()
	return explicit, skin
}

// StudioPrefs returns the current server-authoritative studio skin and /login/ layout/halo preferences.
func (h *Handler) StudioPrefs() (bool, string, string, string) {
	v := h.studioSkin.Load()
	if v == nil {
		return false, "", DefaultLoginLayout, DefaultLoginHalo
	}
	st, ok := v.(studioSkinState)
	if !ok {
		return false, "", DefaultLoginLayout, DefaultLoginHalo
	}
	return st.explicit, st.skin, NormalizeLoginLayout(st.loginLayout), NormalizeLoginHalo(st.loginHalo)
}

const labsRoot = "/opt/unetlab/labs"

var wsHalfCloseGrace = 5 * time.Second

func validateLabTargetPath(raw string) string {
	cand := strings.TrimSpace(raw)
	if cand == "" || strings.ContainsAny(cand, "\x00\\") {
		return ""
	}
	for _, seg := range strings.Split(cand, "/") {
		if seg == ".." {
			return ""
		}
	}
	cleaned := path.Clean(cand)
	if !strings.HasPrefix(cleaned, labsRoot+"/") || !strings.HasSuffix(strings.ToLower(cleaned), ".unl") {
		return ""
	}
	return cleaned
}

func resolveLabUNLPath(sess *auth.LabSession) string {
	if sess == nil {
		return ""
	}
	p := strings.TrimSpace(sess.Path)
	fn := strings.TrimSpace(sess.Filename)
	if p == "" && fn == "" {
		return ""
	}
	var candidate string
	switch {
	case p != "" && strings.HasSuffix(strings.ToLower(p), ".unl"):
		candidate = p
	case p != "" && fn != "":
		if !strings.HasSuffix(strings.ToLower(fn), ".unl") {
			fn += ".unl"
		}
		candidate = strings.TrimRight(p, "/") + "/" + strings.TrimLeft(fn, "/")
	case fn != "":
		if !strings.HasSuffix(strings.ToLower(fn), ".unl") {
			fn += ".unl"
		}
		candidate = fn
	default:
		return ""
	}
	if strings.ContainsAny(candidate, "\x00\\") {
		return ""
	}
	for _, seg := range strings.Split(candidate, "/") {
		if seg == ".." {
			return ""
		}
	}
	if strings.HasPrefix(candidate, labsRoot+"/") {
		return validateLabTargetPath(candidate)
	}
	rel := strings.TrimLeft(candidate, "/")
	if rel == "" {
		return ""
	}
	return validateLabTargetPath(labsRoot + "/" + rel)
}

func runOutsideCgroupAsync(bin string, args ...string) {
	if sd, err := exec.LookPath("systemd-run"); err == nil {
		sdArgs := append([]string{"--no-block", "--quiet", "--collect", bin}, args...)
		if err := exec.Command(sd, sdArgs...).Run(); err == nil {
			return
		}
	}
	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
		defer cancel()
		_ = exec.CommandContext(ctx, bin, args...).Run()
	}()
}

// DefaultRuntimeHooks wires host pnet-sanitize-labs.py (Bug 17) and pnet-sat-orphan-cleanup.py (Bug 22)
// outside pnet-extd's MemoryMax=32M cgroup via transient systemd-run units.
func DefaultRuntimeHooks() LifecycleHooks {
	return LifecycleHooks{
		OnNodeEditSync: func(targetPath string) {
			cleanTarget := validateLabTargetPath(targetPath)
			if cleanTarget == "" {
				return
			}
			const sanitizer = "/usr/local/bin/pnet-sanitize-labs.py"
			if _, err := os.Stat(sanitizer); err != nil {
				return
			}
			runOutsideCgroupAsync("/usr/bin/python3", sanitizer, cleanTarget)
		},
		OnLabTeardown: func() {
			const reaper = "/usr/local/bin/pnet-sat-orphan-cleanup.py"
			if _, err := os.Stat(reaper); err != nil {
				return
			}
			runOutsideCgroupAsync("/usr/bin/python3", reaper, "--master-safe", "--immediate")
		},
	}
}

// New creates the ultra-lean reverse proxy forwarding to upstreamBase (e.g. http://127.0.0.1:8024).
func New(upstreamBase string, ac *auth.Client) (*Handler, error) {
	u, err := url.Parse(upstreamBase)
	if err != nil {
		return nil, err
	}
	rp := &httputil.ReverseProxy{
		Rewrite: func(pr *httputil.ProxyRequest) {
			inHost := pr.In.Host
			trustProxy := os.Getenv("EVE_PNET_NO_TLS") == "1"
			inXFH := pr.In.Header.Get("X-Forwarded-Host")
			inXFP := pr.In.Header.Get("X-Forwarded-Proto")
			pr.SetURL(u)
			if trustProxy {
				pr.SetXForwarded()
			} else if clientIP := auth.ClientIP(pr.In); clientIP != "" {
				pr.Out.Header.Set("X-Forwarded-For", clientIP)
				pr.Out.Header.Set("X-Real-IP", clientIP)
			} else {
				pr.Out.Header.Del("X-Real-IP")
			}
			effHost := inHost
			if trustProxy && inXFH != "" {
				effHost = inXFH
			}
			if effHost != "" {
				pr.Out.Host = effHost
				pr.Out.Header.Set("X-Forwarded-Host", effHost)
			}
			if trustProxy && inXFP != "" {
				pr.Out.Header.Set("X-Forwarded-Proto", inXFP)
			} else if pr.In.TLS != nil {
				pr.Out.Header.Set("X-Forwarded-Proto", "https")
			} else {
				pr.Out.Header.Set("X-Forwarded-Proto", "http")
			}
			// Ensure HTML entrypoint responses arrive uncompressed and never 304-bypass
			// in-memory loader or server-authoritative studio skin injection after reloads/upgrades.
			if isInjectableHTMLPath(pr.In.URL.Path) || isStudioSkinHTMLPath(pr.In.URL.Path) || isAuthGet(pr.In) {
				pr.Out.Header.Del("Accept-Encoding")
				pr.Out.Header.Del("If-Modified-Since")
				pr.Out.Header.Del("If-None-Match")
			}
		},
		FlushInterval: -1,
		BufferPool:    byteSlicePool{},
		Transport: &http.Transport{
			Proxy:                 http.ProxyFromEnvironment,
			MaxIdleConns:          128,
			MaxIdleConnsPerHost:   64,
			IdleConnTimeout:       90 * time.Second,
			ExpectContinueTimeout: 1 * time.Second,
		},
	}

	h := &Handler{
		upstreamURL:  u,
		upstreamAddr: u.Host,
		rp:           rp,
		authClient:   ac,
		sfInFlight:   make(map[string]*flightCall),
	}
	rp.ModifyResponse = h.modifyResponse
	return h, nil
}

type byteSlicePool struct{}

func (byteSlicePool) Get() []byte  { return *copyBufPool.Get().(*[]byte) }
func (byteSlicePool) Put(b []byte) { copyBufPool.Put(&b) }

func isWebSocketUpgrade(r *http.Request) bool {
	return strings.EqualFold(r.Header.Get("Upgrade"), "websocket") &&
		strings.Contains(strings.ToLower(r.Header.Get("Connection")), "upgrade")
}

func isInjectableHTMLPath(p string) bool {
	if p == "/" || p == "/index.html" {
		return true
	}
	for _, skip := range []string{
		"/api/", "/ext/", "/labstate/", "/telnet/", "/capture/",
		"/console/http/", "/guacamole/", "/assets-common/", "/images/",
		"/uploads/", "/ws/", "/status/", "/branding/", "/node-errors/",
		"/cluster/", "/users/",
	} {
		if strings.HasPrefix(p, skip) {
			return false
		}
	}
	base := path.Base(strings.TrimSuffix(p, "/"))
	if base != "." && base != "/" && strings.Contains(base, ".") && !strings.HasSuffix(p, ".html") {
		return false
	}
	switch {
	case p == "/main", strings.HasPrefix(p, "/main/"):
		return true
	case p == "/lab", strings.HasPrefix(p, "/lab/"):
		return true
	case strings.HasPrefix(p, "/themes/"):
		return true
	case p == "/console", p == "/console/", p == "/console/console.html", p == "/console/index.html":
		return true
	}
	return false
}

func isStudioSkinHTMLPath(p string) bool {
	if isInjectableHTMLPath(p) {
		return true
	}
	switch {
	case p == "/login", strings.HasPrefix(p, "/login/"):
		return true
	case p == "/console/captures.html":
		return true
	}
	return false
}

func isAuthGet(r *http.Request) bool {
	return r.Method == http.MethodGet && r.URL.Path == "/api/auth"
}

func isCoalesceableReadPoll(r *http.Request) bool {
	if r.Method != http.MethodGet {
		return false
	}
	switch r.URL.Path {
	case "/api/labs/session/linkstats",
		"/api/labs/session/placements",
		"/api/labs/session/wifi",
		"/api/labs/session/annotations",
		"/api/labs/session/nodes",
		"/api/labs/session/networks",
		"/api/labs/session/links":
		return true
	}
	return false
}

func isSessionWritePath(r *http.Request) bool {
	if !strings.HasPrefix(r.URL.Path, "/api/labs/session/") {
		return false
	}
	switch r.Method {
	case http.MethodPost, http.MethodPut, http.MethodDelete, http.MethodPatch:
		return true
	}
	return false
}

func isNodeEditSyncPath(p string) bool {
	return p == "/api/labs/session/nodes/edit" || strings.HasPrefix(p, "/api/labs/session/cluster/")
}

func isTeardownTriggerPath(p string) bool {
	switch p {
	case "/api/labs/session/nodes/stop",
		"/api/labs/session/nodes/wipe",
		"/api/labs/session/nodes/delete",
		"/api/labs/session/factory/destroy":
		return true
	}
	return false
}

func sessionShardIndex(r *http.Request) int {
	h := fnv.New32a()
	_, _ = io.WriteString(h, r.Header.Get("Cookie"))
	return int(h.Sum32() % 64)
}

func writeCapturedResponse(w http.ResponseWriter, status int, hdr http.Header, body []byte) {
	for k, vals := range hdr {
		for _, v := range vals {
			w.Header().Add(k, v)
		}
	}
	w.WriteHeader(status)
	if len(body) > 0 && status != http.StatusNoContent && status != http.StatusNotModified {
		_, _ = w.Write(body)
	}
}

func (h *Handler) triggerAsyncTeardown() {
	fn := h.Hooks.OnLabTeardown
	if fn == nil {
		return
	}
	if !h.teardownBusy.CompareAndSwap(false, true) {
		h.teardownMore.Store(true)
		return
	}
	go func() {
		defer h.teardownBusy.Store(false)
		for {
			h.teardownMore.Store(false)
			fn()
			if !h.teardownMore.Load() {
				break
			}
		}
	}()
}

// ServeHTTP handles WebSocket upgrades, PAT v2 universal gate, MCP wireless tool extensions,
// GAP-02 policy gates, polling singleflight, per-session write serialization, Bug 17/22 hooks,
// and upstream reverse proxy.
func (h *Handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if h.enforcePATv2Gate(w, r) {
		return
	}
	if h.handleMCPIntercept(w, r) {
		return
	}
	if h.enforceConsolePolicyRequest(w, r) {
		return
	}
	if isWebSocketUpgrade(r) {
		h.spliceWebSocket(w, r)
		return
	}
	if isCoalesceableReadPoll(r) {
		key := r.Method + "|" + r.URL.RequestURI() + "|" + r.Header.Get("Cookie") + "|" + r.Header.Get("Accept-Encoding") + "|" + r.Header.Get("Accept") + "|" + r.Header.Get("Range") + "|" + r.Header.Get("If-None-Match")
		h.sfMu.Lock()
		if call, ok := h.sfInFlight[key]; ok {
			h.sfMu.Unlock()
			call.wg.Wait()
			writeCapturedResponse(w, call.status, call.hdr, call.body)
			return
		}
		call := &flightCall{status: http.StatusBadGateway}
		call.wg.Add(1)
		h.sfInFlight[key] = call
		h.sfMu.Unlock()

		func() {
			defer func() {
				if recErr := recover(); recErr != nil {
					call.status = http.StatusBadGateway
					call.hdr = make(http.Header)
					call.body = nil
				}
				h.sfMu.Lock()
				delete(h.sfInFlight, key)
				h.sfMu.Unlock()
				call.wg.Done()
			}()
			pctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
			defer cancel()
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r.Clone(pctx))
			call.status = rec.status
			call.hdr = rec.hdr.Clone()
			call.body = append([]byte(nil), rec.buf.Bytes()...)
		}()

		writeCapturedResponse(w, call.status, call.hdr, call.body)
		return
	}

	if isSessionWritePath(r) {
		mu := &h.writeLocks[sessionShardIndex(r)]
		mu.Lock()
		defer mu.Unlock()

		reqPath := r.URL.Path
		if h.Hooks.OnNodeEditSync != nil && isNodeEditSyncPath(reqPath) {
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r)
			if rec.status >= 200 && rec.status < 300 {
				targetPath := ""
				if h.authClient != nil {
					fctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
					if sess, err := h.authClient.FetchLabSession(r.Clone(fctx)); err == nil {
						targetPath = resolveLabUNLPath(sess)
					}
					cancel()
				}
				if targetPath != "" {
					h.Hooks.OnNodeEditSync(targetPath)
				}
			}
			writeCapturedResponse(w, rec.status, rec.hdr, rec.buf.Bytes())
			return
		}
		if h.Hooks.OnLabTeardown != nil && isTeardownTriggerPath(reqPath) {
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r)
			if rec.status >= 200 && rec.status < 300 {
				h.triggerAsyncTeardown()
			}
			writeCapturedResponse(w, rec.status, rec.hdr, rec.buf.Bytes())
			return
		}
	}

	h.rp.ServeHTTP(w, r)
}

func (h *Handler) enforcePATv2Gate(w http.ResponseWriter, r *http.Request) bool {
	raw := auth.ExtractBearer(r)
	if raw == "" || !pat.IsPATv2(raw) {
		return false
	}
	if h.PATs == nil {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.WriteHeader(http.StatusServiceUnavailable)
		_, _ = io.WriteString(w, `{"error":{"code":"pat_unavailable","message":"PAT v2 store unavailable"}}`)
		return true
	}
	start := time.Now()
	clientIP := auth.ClientIP(r)
	rec, err := h.PATs.Verify(raw)
	if err != nil {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.WriteHeader(http.StatusUnauthorized)
		_, _ = io.WriteString(w, `{"error":{"code":"unauthorized","message":"invalid or revoked PAT v2 token"}}`)
		return true
	}
	labHint := r.URL.Query().Get("lab_path")
	ev := h.PATs.Evaluate(rec, r.Method, r.URL.Path, labHint, clientIP)
	if !ev.Allowed {
		h.PATs.RecordAudit(rec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, ev.HTTPStatus, time.Since(start).Milliseconds())
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.WriteHeader(ev.HTTPStatus)
		_ = json.NewEncoder(w).Encode(map[string]any{
			"error": map[string]any{
				"code":           ev.Code,
				"message":        ev.Reason,
				"required_scope": ev.RequiredScope,
			},
		})
		return true
	}
	rs := h.PATs.AllowRate(rec)
	w.Header().Set("X-RateLimit-Limit", strconv.Itoa(rs.Limit))
	w.Header().Set("X-RateLimit-Remaining", strconv.Itoa(rs.Remaining))
	w.Header().Set("X-RateLimit-Reset", strconv.FormatInt(rs.ResetUnix, 10))
	if !rs.Allowed {
		w.Header().Set("Retry-After", strconv.Itoa(rs.RetrySec))
		h.PATs.RecordAudit(rec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, http.StatusTooManyRequests, time.Since(start).Milliseconds())
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		w.WriteHeader(http.StatusTooManyRequests)
		_, _ = io.WriteString(w, `{"error":{"code":"rate_limited","message":"token RPM limit exceeded"}}`)
		return true
	}
	h.PATs.RecordAudit(rec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, http.StatusOK, time.Since(start).Milliseconds())
	return false
}

type mcpNativeToken struct {
	Hash  string `json:"hash"`
	Pod   int    `json:"pod"`
	Level string `json:"level"`
}

func (h *Handler) mcpConfigFilePath() string {
	if strings.TrimSpace(h.mcpConfigPath) != "" {
		return h.mcpConfigPath
	}
	return "/opt/unetlab/data/ai/config.json"
}

func (h *Handler) loadMCPConfig() (bool, string, []mcpNativeToken) {
	cfgPath := h.mcpConfigFilePath()
	st, err := os.Stat(cfgPath)
	if err != nil {
		return false, "", nil
	}
	h.mcpCfgMu.Lock()
	defer h.mcpCfgMu.Unlock()
	if !st.ModTime().IsZero() && st.ModTime().Equal(h.mcpCfgModTime) && st.Size() == h.mcpCfgSize {
		return true, h.mcpCfgBridge, h.mcpCfgTokens
	}
	raw, err := os.ReadFile(cfgPath)
	if err != nil {
		return false, "", nil
	}
	var doc struct {
		MCP struct {
			BridgeSecret string           `json:"bridge_secret"`
			Tokens       []mcpNativeToken `json:"tokens"`
		} `json:"mcp"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil {
		return false, "", nil
	}
	h.mcpCfgModTime = st.ModTime()
	h.mcpCfgSize = st.Size()
	h.mcpCfgBridge = strings.TrimSpace(doc.MCP.BridgeSecret)
	h.mcpCfgTokens = doc.MCP.Tokens
	return true, h.mcpCfgBridge, h.mcpCfgTokens
}

func patHasScope(rec *pat.Record, want string) bool {
	if rec == nil {
		return false
	}
	for _, s := range rec.Scopes {
		if s == want {
			return true
		}
	}
	return false
}

func patMCPLevel(rec *pat.Record) string {
	switch {
	case patHasScope(rec, "cli:exec"):
		return "console"
	case patHasScope(rec, "sessions:exec"):
		return "operate"
	case patHasScope(rec, "labs:write"):
		return "build"
	default:
		return "read"
	}
}

func mergeWirelessToolsIntoJSON(body []byte, tools []mcpext.ToolDef) ([]byte, bool) {
	if len(tools) == 0 {
		return body, true
	}
	var out map[string]any
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, false
	}
	resMap, ok := out["result"].(map[string]any)
	if !ok {
		return nil, false
	}
	existing, _ := resMap["tools"].([]any)
	seen := make(map[string]bool, len(existing))
	for _, item := range existing {
		if m, ok := item.(map[string]any); ok {
			if nm, ok := m["name"].(string); ok {
				seen[nm] = true
			}
		}
	}
	for _, wt := range tools {
		if !seen[wt.Name] {
			existing = append(existing, wt)
		}
	}
	resMap["tools"] = existing
	out["result"] = resMap
	merged, err := json.Marshal(out)
	if err != nil {
		return nil, false
	}
	return merged, true
}

func mergeWirelessToolsIntoSSE(body []byte, tools []mcpext.ToolDef) ([]byte, bool) {
	if len(tools) == 0 {
		return body, true
	}
	lines := strings.Split(string(body), "\n")
	changed := false
	for i, line := range lines {
		trimmed := strings.TrimRight(line, "\r")
		if !strings.HasPrefix(trimmed, "data:") {
			continue
		}
		payload := strings.TrimSpace(strings.TrimPrefix(trimmed, "data:"))
		if payload == "" || payload == "[DONE]" {
			continue
		}
		if merged, ok := mergeWirelessToolsIntoJSON([]byte(payload), tools); ok {
			suffix := ""
			if strings.HasSuffix(line, "\r") {
				suffix = "\r"
			}
			lines[i] = "data: " + string(merged) + suffix
			changed = true
		}
	}
	if !changed {
		return nil, false
	}
	return []byte(strings.Join(lines, "\n")), true
}

func stripMCPBridgeHeaders(h http.Header) {
	h.Del("X-PNET-MCP-Bridge-Secret")
	h.Del("X-PNET-MCP-Pod")
	h.Del("X-PNET-MCP-Level")
}

func copyMCPHeaders(dst, src http.Header) {
	for _, key := range []string{"Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "MCP-Protocol-Version", "Last-Event-ID"} {
		if vals := src.Values(key); len(vals) > 0 {
			for _, v := range vals {
				dst.Add(key, v)
			}
		}
	}
	stripMCPBridgeHeaders(dst)
}

type mcpAuthCtx struct {
	patRec       *pat.Record
	bridgeSecret string
	nativeLevel  string
	nativeFound  bool
	cfgPresent   bool
}

func (h *Handler) resolveMCPAuth(r *http.Request) mcpAuthCtx {
	cfgPresent, bridgeSecret, nativeTokens := h.loadMCPConfig()
	ctx := mcpAuthCtx{
		bridgeSecret: bridgeSecret,
		cfgPresent:   cfgPresent,
	}
	raw := auth.ExtractBearer(r)
	if raw == "" {
		return ctx
	}
	if pat.IsPATv2(raw) && h.PATs != nil {
		if rec, err := h.PATs.Verify(raw); err == nil {
			ctx.patRec = rec
		}
		return ctx
	}
	if cfgPresent {
		sum := sha256.Sum256([]byte(strings.TrimSpace(raw)))
		want := hex.EncodeToString(sum[:])
		for _, tok := range nativeTokens {
			if tok.Hash != "" && strings.EqualFold(tok.Hash, want) {
				lv := strings.ToLower(strings.TrimSpace(tok.Level))
				if lv == "" {
					lv = "operate"
				}
				ctx.nativeFound = true
				ctx.nativeLevel = lv
				break
			}
		}
	}
	return ctx
}

func (m mcpAuthCtx) wirelessToolsForList() []mcpext.ToolDef {
	if m.patRec != nil {
		if patHasScope(m.patRec, "wireless:write") {
			return mcpext.WirelessTools
		}
		if patHasScope(m.patRec, "wireless:read") {
			return mcpext.ReadOnlyWirelessTools
		}
		return nil
	}
	if m.nativeFound && m.nativeLevel == "read" {
		return mcpext.ReadOnlyWirelessTools
	}
	return mcpext.WirelessTools
}

func (h *Handler) forwardMCPUpstream(r *http.Request, body []byte, actx mcpAuthCtx) (*http.Response, error) {
	var rd io.Reader
	if body != nil {
		rd = bytes.NewReader(body)
	}
	req, err := http.NewRequestWithContext(r.Context(), r.Method, h.mcpUpstreamURL, rd)
	if err != nil {
		return nil, err
	}
	copyMCPHeaders(req.Header, r.Header)
	if actx.patRec != nil && actx.bridgeSecret != "" {
		req.Header.Del("Authorization")
		req.Header.Set("X-PNET-MCP-Bridge-Secret", actx.bridgeSecret)
		req.Header.Set("X-PNET-MCP-Pod", strconv.Itoa(actx.patRec.Pod))
		req.Header.Set("X-PNET-MCP-Level", patMCPLevel(actx.patRec))
	}
	if req.Header.Get("Content-Type") == "" && body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if req.Header.Get("Accept") == "" {
		req.Header.Set("Accept", "application/json, text/event-stream")
	}
	return h.mcpClient.Do(req)
}

func (h *Handler) verifyMCPUpstreamAuth(r *http.Request) (int, error) {
	if strings.TrimSpace(r.Header.Get("Authorization")) == "" {
		return http.StatusUnauthorized, nil
	}
	probe := []byte(`{"jsonrpc":"2.0","id":0,"method":"ping","params":{}}`)
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost, h.mcpUpstreamURL, bytes.NewReader(probe))
	if err != nil {
		return 0, err
	}
	copyMCPHeaders(req.Header, r.Header)
	req.Header.Set("Content-Type", "application/json")
	if req.Header.Get("Accept") == "" {
		req.Header.Set("Accept", "application/json, text/event-stream")
	}
	resp, err := h.mcpClient.Do(req)
	if err != nil {
		return 0, err
	}
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4096))
	_ = resp.Body.Close()
	return resp.StatusCode, nil
}

func (h *Handler) writeWirelessToolsOnly(w http.ResponseWriter, rpcID any, tools []mcpext.ToolDef) {
	if tools == nil {
		tools = []mcpext.ToolDef{}
	}
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"jsonrpc": "2.0",
		"id":      rpcID,
		"result":  map[string]any{"tools": tools},
	})
}

func (h *Handler) streamMCPResponse(w http.ResponseWriter, resp *http.Response) {
	defer resp.Body.Close()
	hdr := resp.Header.Clone()
	hdr.Del("Transfer-Encoding")
	for k, vals := range hdr {
		for _, v := range vals {
			w.Header().Add(k, v)
		}
	}
	w.WriteHeader(resp.StatusCode)
	flusher, _ := w.(http.Flusher)
	bufp := copyBufPool.Get().(*[]byte)
	defer copyBufPool.Put(bufp)
	buf := *bufp
	for {
		n, rerr := resp.Body.Read(buf)
		if n > 0 {
			_, _ = w.Write(buf[:n])
			if flusher != nil {
				flusher.Flush()
			}
		}
		if rerr != nil {
			break
		}
	}
}

func (h *Handler) handleMCPIntercept(w http.ResponseWriter, r *http.Request) bool {
	if h.Wireless == nil {
		return false
	}
	if r.URL.Path != "/mcp" && r.URL.Path != "/mcp/" {
		return false
	}
	stripMCPBridgeHeaders(r.Header)
	actx := h.resolveMCPAuth(r)

	// Streamable HTTP session/SSE channel (GET/DELETE) forwarded when native 8.4.7 MCP is configured.
	if r.Method != http.MethodPost {
		if h.mcpUpstreamURL == "" || h.mcpClient == nil || (r.Method != http.MethodGet && r.Method != http.MethodDelete) {
			return false
		}
		resp, err := h.forwardMCPUpstream(r, nil, actx)
		if err != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadGateway)
			_, _ = io.WriteString(w, `{"error":{"code":"mcp_upstream_unavailable","message":"upstream MCP server unreachable"}}`)
			return true
		}
		h.streamMCPResponse(w, resp)
		return true
	}

	raw, err := io.ReadAll(io.LimitReader(r.Body, 1<<20))
	if err != nil {
		return false
	}
	r.Body = io.NopCloser(bytes.NewReader(raw))

	var rpc struct {
		JSONRPC string          `json:"jsonrpc"`
		ID      any             `json:"id"`
		Method  string          `json:"method"`
		Params  json.RawMessage `json:"params"`
	}
	if err := json.Unmarshal(raw, &rpc); err != nil {
		return false
	}
	switch rpc.Method {
	case "tools/call":
		var params struct {
			Name      string          `json:"name"`
			Arguments json.RawMessage `json:"arguments"`
		}
		if err := json.Unmarshal(rpc.Params, &params); err == nil && mcpext.IsWirelessTool(params.Name) {
			isRO := mcpext.IsReadOnlyWirelessTool(params.Name)
			if actx.patRec != nil {
				allowed := (isRO && (patHasScope(actx.patRec, "wireless:read") || patHasScope(actx.patRec, "wireless:write"))) ||
					(!isRO && patHasScope(actx.patRec, "wireless:write"))
				if !allowed {
					need := "wireless:write"
					if isRO {
						need = "wireless:read"
					}
					w.Header().Set("Content-Type", "application/json; charset=utf-8")
					w.WriteHeader(http.StatusForbidden)
					_ = json.NewEncoder(w).Encode(map[string]any{
						"jsonrpc": "2.0",
						"id":      rpc.ID,
						"error":   map[string]any{"code": -32003, "message": "missing required scope: " + need},
					})
					return true
				}
			} else if actx.nativeFound {
				if !isRO && actx.nativeLevel == "read" {
					w.Header().Set("Content-Type", "application/json; charset=utf-8")
					w.WriteHeader(http.StatusForbidden)
					_ = json.NewEncoder(w).Encode(map[string]any{
						"jsonrpc": "2.0",
						"id":      rpc.ID,
						"error":   map[string]any{"code": -32003, "message": "read-level MCP token cannot invoke mutating wireless tool"},
					})
					return true
				}
			} else if h.mcpUpstreamURL != "" && h.mcpClient != nil {
				if authStatus, authErr := h.verifyMCPUpstreamAuth(r); authErr != nil {
					w.Header().Set("Content-Type", "application/json; charset=utf-8")
					w.WriteHeader(http.StatusBadGateway)
					_ = json.NewEncoder(w).Encode(map[string]any{
						"jsonrpc": "2.0",
						"id":      rpc.ID,
						"error":   map[string]any{"code": -32000, "message": "upstream MCP server unreachable"},
					})
					return true
				} else if authStatus == http.StatusUnauthorized || authStatus == http.StatusForbidden {
					w.Header().Set("Content-Type", "application/json; charset=utf-8")
					w.WriteHeader(authStatus)
					_ = json.NewEncoder(w).Encode(map[string]any{
						"jsonrpc": "2.0",
						"id":      rpc.ID,
						"error":   map[string]any{"code": -32001, "message": "missing or invalid bearer token"},
					})
					return true
				}
			}
			result, ok := mcpext.CallTool(h.Wireless, h.PCAP, params.Name, params.Arguments)
			if !ok {
				return false
			}
			txt, _ := json.Marshal(result)
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusOK)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"jsonrpc": "2.0",
				"id":      rpc.ID,
				"result": map[string]any{
					"content": []map[string]string{{"type": "text", "text": string(txt)}},
				},
			})
			return true
		}
		if h.mcpUpstreamURL == "" || h.mcpClient == nil {
			return false
		}
		resp, ferr := h.forwardMCPUpstream(r, raw, actx)
		if ferr != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadGateway)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"jsonrpc": "2.0",
				"id":      rpc.ID,
				"error":   map[string]any{"code": -32000, "message": "upstream MCP server unreachable"},
			})
			return true
		}
		h.streamMCPResponse(w, resp)
		return true

	case "tools/list":
		wlTools := actx.wirelessToolsForList()
		var (
			status int
			hdr    http.Header
			body   []byte
		)
		if h.mcpUpstreamURL != "" && h.mcpClient != nil {
			resp, ferr := h.forwardMCPUpstream(r, raw, actx)
			if ferr != nil {
				h.writeWirelessToolsOnly(w, rpc.ID, wlTools)
				return true
			}
			status = resp.StatusCode
			hdr = resp.Header.Clone()
			body, _ = io.ReadAll(io.LimitReader(resp.Body, 4<<20))
			_ = resp.Body.Close()
		} else {
			rec := newMemResponseWriter()
			h.rp.ServeHTTP(rec, r)
			status = rec.status
			hdr = rec.hdr.Clone()
			body = rec.buf.Bytes()
		}

		if status == http.StatusOK {
			ct := strings.ToLower(hdr.Get("Content-Type"))
			var (
				merged []byte
				ok     bool
			)
			if strings.Contains(ct, "text/event-stream") {
				merged, ok = mergeWirelessToolsIntoSSE(body, wlTools)
			} else {
				merged, ok = mergeWirelessToolsIntoJSON(body, wlTools)
			}
			if ok {
				hdr.Set("Content-Length", strconv.Itoa(len(merged)))
				hdr.Del("Content-Encoding")
				hdr.Del("Transfer-Encoding")
				writeCapturedResponse(w, status, hdr, merged)
				return true
			}
		}
		if status == http.StatusMethodNotAllowed || status == http.StatusNotFound {
			h.writeWirelessToolsOnly(w, rpc.ID, wlTools)
			return true
		}
		writeCapturedResponse(w, status, hdr, body)
		return true

	default:
		if h.mcpUpstreamURL == "" || h.mcpClient == nil {
			return false
		}
		resp, ferr := h.forwardMCPUpstream(r, raw, actx)
		if ferr != nil {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.WriteHeader(http.StatusBadGateway)
			_ = json.NewEncoder(w).Encode(map[string]any{
				"jsonrpc": "2.0",
				"id":      rpc.ID,
				"error":   map[string]any{"code": -32000, "message": "upstream MCP server unreachable"},
			})
			return true
		}
		h.streamMCPResponse(w, resp)
		return true
	}
}

func (h *Handler) enforceConsolePolicyRequest(w http.ResponseWriter, r *http.Request) bool {
	if h.authClient == nil || h.authClient.Policies == nil {
		return false
	}
	path := r.URL.Path

	// Block self-service console switch when user/role is locked by admin (query or form body).
	if path == "/users/api.php" && r.Method == http.MethodPost {
		act := r.URL.Query().Get("action")
		if act == "" {
			if raw, rerr := io.ReadAll(io.LimitReader(r.Body, 4096)); rerr == nil {
				r.Body = io.NopCloser(bytes.NewReader(raw))
				if vals, perr := url.ParseQuery(string(raw)); perr == nil {
					act = vals.Get("action")
				}
			}
		}
		if act == "set_html5" {
			u, err := h.authClient.Authenticate(r)
			if err == nil && u != nil {
				pol := h.authClient.Policies.EffectivePolicy(u.Username, u.Role)
				if pol.Default != auth.ModeAny {
					w.Header().Set("Content-Type", "application/json")
					w.WriteHeader(http.StatusForbidden)
					_, _ = io.WriteString(w, `{"result":false,"message":"Console mode is locked by administrator policy (`+string(pol.Default)+`)"}`)
					return true
				}
			}
		}
	}

	// Block HTML5 console shell, direct proxy paths & token minting when effective policy is forced native.
	isTokenMint := strings.HasPrefix(path, "/console/token_mint.php")
	isConsoleShell := path == "/console" || path == "/console/" || strings.HasPrefix(path, "/console/index.html") || strings.HasPrefix(path, "/console/console.html") || strings.HasPrefix(path, "/console/http/") || strings.HasPrefix(path, "/guacamole/") || strings.HasPrefix(path, "/telnet/")
	if isConsoleShell || isTokenMint {
		u, err := h.authClient.Authenticate(r)
		if err == nil && u != nil {
			pol := h.authClient.Policies.EffectivePolicy(u.Username, u.Role)
			effective := pol.Default
			rawNodes := strings.TrimSpace(r.URL.Query().Get("nodes"))
			if rawNodes == "" {
				rawNodes = strings.TrimSpace(r.URL.Query().Get("node"))
			}
			if rawNodes != "" {
				if forcedNative, resolved := h.anyRequestedNodeForcedNative(r, rawNodes, pol); resolved {
					if forcedNative {
						effective = auth.ModeNative
					} else {
						effective = auth.ModeAny
					}
				}
			} else if proto := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("type"))); proto != "" {
				effective = pol.ModeForProtocol(proto)
			}
			if effective == auth.ModeNative {
				if isTokenMint {
					w.Header().Set("Content-Type", "application/json")
					w.WriteHeader(http.StatusForbidden)
					_, _ = io.WriteString(w, `{"result":false,"message":"HTML5 console is disabled by administrator policy (forced Native Console)."}`)
				} else {
					w.Header().Set("Content-Type", "text/html; charset=utf-8")
					w.WriteHeader(http.StatusForbidden)
					_, _ = io.WriteString(w, "<!doctype html><html><body><h3>HTML5 console is disabled by administrator policy (forced Native Console).</h3></body></html>")
				}
				return true
			}
		}
	}
	return false
}

func (h *Handler) anyRequestedNodeForcedNative(r *http.Request, rawNodes string, pol auth.ConsolePolicyEntry) (bool, bool) {
	type minNode struct {
		Console string `json:"console"`
	}
	nodes, err := auth.FetchUpstreamJSON[map[string]minNode](h.authClient, r, "/api/labs/session/nodes")
	if err != nil || nodes == nil {
		return false, false
	}
	checked := 0
	for _, id := range strings.Split(rawNodes, ",") {
		id = strings.TrimSpace(id)
		if id == "" {
			continue
		}
		n, ok := (*nodes)[id]
		if !ok {
			continue
		}
		checked++
		proto := strings.ToLower(strings.TrimSpace(n.Console))
		if proto == "" {
			proto = "telnet"
		}
		if pol.ModeForProtocol(proto) == auth.ModeNative {
			return true, true
		}
	}
	return false, checked > 0
}

func (h *Handler) modifyResponse(resp *http.Response) error {
	if resp == nil || resp.Request == nil {
		return nil
	}
	reqPath := resp.Request.URL.Path

	// Inject /ext/loader.js and server-authoritative Azam Studio skin meta in-memory (zero disk edits).
	injLoader := isInjectableHTMLPath(reqPath)
	injSkin := isStudioSkinHTMLPath(reqPath)
	if resp.StatusCode == http.StatusOK &&
		(injLoader || injSkin) &&
		strings.Contains(strings.ToLower(resp.Header.Get("Content-Type")), "text/html") &&
		resp.Header.Get("Content-Encoding") == "" {
		body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
		_ = resp.Body.Close()
		if err != nil {
			return err
		}
		modified := body
		if injLoader {
			modified = InjectLoaderIntoHTML(modified)
		}
		if injSkin {
			explicit, skin, loginLayout, loginHalo := h.StudioPrefs()
			modified = InjectStudioSkinMeta(modified, explicit, skin)
			if reqPath == "/login" || strings.HasPrefix(reqPath, "/login/") || reqPath == "/main" || strings.HasPrefix(reqPath, "/main/") {
				modified = InjectLoginPrefsMeta(modified, loginLayout, loginHalo)
			}
		}
		resp.Body = io.NopCloser(bytes.NewReader(modified))
		resp.ContentLength = int64(len(modified))
		resp.Header.Set("Content-Length", strconv.Itoa(len(modified)))
		resp.Header.Del("ETag")
		resp.Header.Del("Last-Modified")
		resp.Header.Set("Cache-Control", "no-store, no-cache, must-revalidate")
		resp.Header.Set("Pragma", "no-cache")
		return nil
	}

	// Enrich /api/auth GET payload with enforced html5 value + console_policy metadata.
	if resp.StatusCode == http.StatusOK &&
		isAuthGet(resp.Request) &&
		h.authClient != nil &&
		h.authClient.Policies != nil &&
		strings.Contains(strings.ToLower(resp.Header.Get("Content-Type")), "application/json") &&
		resp.Header.Get("Content-Encoding") == "" {
		body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		_ = resp.Body.Close()
		if err != nil {
			return err
		}
		modified := EnrichAuthPayload(body, h.authClient.Policies)
		resp.Body = io.NopCloser(bytes.NewReader(modified))
		resp.ContentLength = int64(len(modified))
		resp.Header.Set("Content-Length", strconv.Itoa(len(modified)))
		return nil
	}

	return nil
}

// InjectLoaderIntoHTML inserts the same-origin /ext/loader.js module tag cleanly before </body>
// (or </head> fallback) without duplicating on repeated calls.
func InjectLoaderIntoHTML(html []byte) []byte {
	if bytes.Contains(html, []byte("/ext/loader.js")) {
		return html
	}
	tag := []byte("\n\t" + LoaderTag + "\n")
	if idx := bytes.LastIndex(bytes.ToLower(html), []byte("</body>")); idx >= 0 {
		out := make([]byte, 0, len(html)+len(tag))
		out = append(out, html[:idx]...)
		out = append(out, tag...)
		out = append(out, html[idx:]...)
		return out
	}
	if idx := bytes.LastIndex(bytes.ToLower(html), []byte("</head>")); idx >= 0 {
		out := make([]byte, 0, len(html)+len(tag))
		out = append(out, html[:idx]...)
		out = append(out, tag...)
		out = append(out, html[idx:]...)
		return out
	}
	return append(html, tag...)
}

// InjectStudioSkinMeta injects, replaces, or strips <meta name="azam-default-skin"> strictly
// inside the <head>...</head> slice right after opening <head> (zero FOUC, never touches <body>).
func InjectStudioSkinMeta(html []byte, explicit bool, skin string) []byte {
	if !explicit {
		return html
	}
	lower := bytes.ToLower(html)
	openLoc := headOpenRe.FindIndex(html)
	closeIdx := bytes.Index(lower, []byte("</head>"))
	if openLoc == nil || closeIdx < openLoc[1] {
		return html
	}
	headInner := html[openLoc[1]:closeIdx]
	s := strings.TrimSpace(skin)
	if !ValidStudioSkin(s) {
		cleaned := studioSkinMetaRe.ReplaceAll(headInner, nil)
		out := make([]byte, 0, len(html))
		out = append(out, html[:openLoc[1]]...)
		out = append(out, cleaned...)
		out = append(out, html[closeIdx:]...)
		return out
	}
	meta := []byte(`<meta name="azam-default-skin" content="` + s + `">`)
	if studioSkinMetaRe.Match(headInner) {
		replaced := studioSkinMetaRe.ReplaceAll(headInner, append(meta, '\n'))
		out := make([]byte, 0, len(html)+len(meta))
		out = append(out, html[:openLoc[1]]...)
		out = append(out, replaced...)
		out = append(out, html[closeIdx:]...)
		return out
	}
	tag := append(append([]byte("\n\t"), meta...), '\n')
	out := make([]byte, 0, len(html)+len(tag))
	out = append(out, html[:openLoc[1]]...)
	out = append(out, tag...)
	out = append(out, html[openLoc[1]:]...)
	return out
}

func injectHeadMeta(html []byte, re *regexp.Regexp, name, val string) []byte {
	lower := bytes.ToLower(html)
	openLoc := headOpenRe.FindIndex(html)
	closeIdx := bytes.Index(lower, []byte("</head>"))
	if openLoc == nil || closeIdx < openLoc[1] {
		return html
	}
	headInner := html[openLoc[1]:closeIdx]
	meta := []byte(`<meta name="` + name + `" content="` + val + `">`)
	if re.Match(headInner) {
		replaced := re.ReplaceAll(headInner, append(meta, '\n'))
		out := make([]byte, 0, len(html)+len(meta))
		out = append(out, html[:openLoc[1]]...)
		out = append(out, replaced...)
		out = append(out, html[closeIdx:]...)
		return out
	}
	tag := append(append([]byte("\n\t"), meta...), '\n')
	out := make([]byte, 0, len(html)+len(tag))
	out = append(out, html[:openLoc[1]]...)
	out = append(out, tag...)
	out = append(out, html[openLoc[1]:]...)
	return out
}

// InjectLoginPrefsMeta injects or replaces <meta name="azam-login-layout"> and <meta name="azam-login-halo">
// strictly inside <head>...</head> on /login/ responses (zero FOUC, never touches <body>).
func InjectLoginPrefsMeta(html []byte, layout, halo string) []byte {
	out := injectHeadMeta(html, loginLayoutMetaRe, "azam-login-layout", NormalizeLoginLayout(layout))
	out = injectHeadMeta(out, loginHaloMetaRe, "azam-login-halo", NormalizeLoginHalo(halo))
	return out
}

// EnrichAuthPayload injects effective console_policy and enforces html5=0/1 on GET /api/auth responses.
func EnrichAuthPayload(raw []byte, ps *auth.PolicyStore) []byte {
	var doc map[string]any
	if err := json.Unmarshal(raw, &doc); err != nil {
		return raw
	}
	data, ok := doc["data"].(map[string]any)
	if !ok {
		return raw
	}
	uname, _ := data["username"].(string)
	role, _ := data["role"].(string)
	if uname == "" {
		return raw
	}
	pol := ps.EffectivePolicy(uname, role)
	if pol.Default == auth.ModeHTML5 {
		data["html5"] = 1
	} else if pol.Default == auth.ModeNative {
		data["html5"] = 0
	}
	data["console_policy"] = map[string]any{
		"default":   pol.Default,
		"protocols": pol.Protocols,
		"locked":    pol.Default != auth.ModeAny || len(pol.Protocols) > 0,
	}
	doc["data"] = data
	out, err := json.Marshal(doc)
	if err != nil {
		return raw
	}
	return out
}

func (h *Handler) spliceWebSocket(w http.ResponseWriter, r *http.Request) {
	upConn, err := net.DialTimeout("tcp", h.upstreamAddr, 5*time.Second)
	if err != nil {
		http.Error(w, "upstream websocket unavailable", http.StatusBadGateway)
		return
	}

	hj, ok := w.(http.Hijacker)
	if !ok {
		_ = upConn.Close()
		http.Error(w, "hijack unsupported", http.StatusInternalServerError)
		return
	}
	clientConn, clientRW, err := hj.Hijack()
	if err != nil {
		_ = upConn.Close()
		return
	}

	// Preserve client IP & Host for webd console links, origin checks, and throttle logic.
	trustProxy := os.Getenv("EVE_PNET_NO_TLS") == "1"
	if clientIP := auth.ClientIP(r); clientIP != "" && (!trustProxy || r.Header.Get("X-Forwarded-For") == "") {
		r.Header.Set("X-Forwarded-For", clientIP)
		if !trustProxy {
			r.Header.Set("X-Real-IP", clientIP)
		}
	} else if !trustProxy {
		r.Header.Del("X-Real-IP")
	}
	if r.Host != "" && (!trustProxy || r.Header.Get("X-Forwarded-Host") == "") {
		r.Header.Set("X-Forwarded-Host", r.Host)
	}
	if !trustProxy || r.Header.Get("X-Forwarded-Proto") == "" {
		if r.TLS != nil {
			r.Header.Set("X-Forwarded-Proto", "https")
		} else {
			r.Header.Set("X-Forwarded-Proto", "http")
		}
	}
	if r.Host == "" {
		r.Host = h.upstreamAddr
	}
	if err := r.Write(upConn); err != nil {
		_ = upConn.Close()
		_ = clientConn.Close()
		return
	}

	// Flush any buffered bytes received after HTTP headers on client side before splicing.
	if n := clientRW.Reader.Buffered(); n > 0 {
		buf := make([]byte, n)
		if _, rerr := io.ReadFull(clientRW.Reader, buf); rerr == nil {
			_, _ = upConn.Write(buf)
		}
	}

	var closeOnce sync.Once
	forceClose := func() {
		closeOnce.Do(func() {
			_ = upConn.Close()
			_ = clientConn.Close()
		})
	}
	defer forceClose()

	var wg sync.WaitGroup
	wg.Add(2)
	firstDone := make(chan struct{}, 2)
	type closeWriter interface {
		CloseWrite() error
	}
	splice := func(dst net.Conn, src net.Conn) {
		defer wg.Done()
		bufPtr := copyBufPool.Get().(*[]byte)
		defer copyBufPool.Put(bufPtr)
		_, _ = io.CopyBuffer(dst, src, *bufPtr)
		if cw, ok := dst.(closeWriter); ok {
			_ = cw.CloseWrite()
		} else {
			_ = dst.Close()
		}
		if wsHalfCloseGrace > 0 {
			_ = dst.SetReadDeadline(time.Now().Add(wsHalfCloseGrace))
		}
		select {
		case firstDone <- struct{}{}:
		default:
		}
	}
	go splice(upConn, clientConn)
	go splice(clientConn, upConn)

	allDone := make(chan struct{})
	go func() {
		wg.Wait()
		close(allDone)
	}()
	<-firstDone
	grace := wsHalfCloseGrace
	if grace <= 0 {
		grace = 50 * time.Millisecond
	}
	t := time.NewTimer(grace + 250*time.Millisecond)
	select {
	case <-allDone:
		t.Stop()
	case <-t.C:
		forceClose()
		<-allDone
	}
}
