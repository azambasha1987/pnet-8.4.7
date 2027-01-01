package auth

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/pat"
)

const (
	cacheTTL     = 4 * time.Second
	maxCacheSize = 256
)

// Mode represents allowed console mode policy for a user, role, or protocol.
type Mode string

const (
	ModeAny    Mode = "any"
	ModeNative Mode = "native"
	ModeHTML5  Mode = "html5"
)

// ValidMode checks whether m is an allowed forced-console policy value.
func ValidMode(m Mode) bool {
	return m == ModeAny || m == ModeNative || m == ModeHTML5
}

// ConsolePolicyEntry holds forced console rules for a user or role.
type ConsolePolicyEntry struct {
	Default   Mode            `json:"default"`
	Protocols map[string]Mode `json:"protocols,omitempty"` // telnet, ssh, vnc, rdp, spice, html5-desktop
	UpdatedBy string          `json:"updated_by,omitempty"`
	UpdatedAt string          `json:"updated_at,omitempty"`
}

// PolicyStore persists per-role and per-protocol console overrides (GAP-02).
// Per-user console_mode (any/html5/native) is native in PNETLab 8.4.7.
type PolicyStore struct {
	mu          sync.RWMutex
	path        string
	Roles       map[string]ConsolePolicyEntry `json:"roles"`
	RoleAliases map[string]string             `json:"role_aliases,omitempty"` // numeric role ID (from /api/auth) -> lowercased role name
}

// UserInfo represents an authenticated PNETLab session returned by /api/auth.
type UserInfo struct {
	Username string `json:"username"`
	Role     string `json:"role"`
	Pod      int    `json:"pod"`
	HTML5    int    `json:"html5"`
	Folder   string `json:"folder"`
}

// LabSession holds key fields from /api/labs/session/info.
type LabSession struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Filename string `json:"filename"`
	Path     string `json:"path"`
	Lock     int    `json:"lock"`
	Session  int    `json:"session"`
}

// FlexID unmarshals either JSON number or JSON string node IDs cleanly.
type FlexID string

func (f *FlexID) UnmarshalJSON(b []byte) error {
	b = []byte(strings.TrimSpace(string(b)))
	if len(b) == 0 || string(b) == "null" {
		*f = ""
		return nil
	}
	if b[0] == '"' {
		var s string
		if err := json.Unmarshal(b, &s); err != nil {
			return err
		}
		*f = FlexID(s)
		return nil
	}
	*f = FlexID(string(b))
	return nil
}

// NodeSummary holds minimal node metadata fetched from /api/labs/session/nodes.
type NodeSummary struct {
	ID       FlexID   `json:"id"`
	Name     string   `json:"name"`
	Type     string   `json:"type"`
	Template string   `json:"template"`
	Console  string   `json:"console"`
	URL      string   `json:"url"`
	Status   int      `json:"status"`
	Session  int      `json:"session"`
	UUID     string   `json:"uuid"`
	Tags     []string `json:"tags"`
}

type cacheItem struct {
	user      UserInfo
	expiresAt time.Time
}

// Client verifies caller sessions against upstream pnetlab-webd (127.0.0.1:8024)
// using a strictly bounded in-memory cache (zero SQLite dependency, zero DB locking).
type Client struct {
	upstreamBase string
	httpClient   *http.Client
	mu           sync.Mutex
	cache        map[string]cacheItem
	Policies     *PolicyStore
	PATs         *pat.Store
}

// NewClient initializes an auth verifier pointing at loopback webd (e.g. http://127.0.0.1:8024).
func NewClient(upstreamBase, policyPath string) *Client {
	if upstreamBase == "" {
		upstreamBase = "http://127.0.0.1:8024"
	}
	if policyPath == "" {
		policyPath = filepath.Join(common.DataRoot, "console-policy.json")
	}
	ps := &PolicyStore{
		path:        policyPath,
		Roles:       make(map[string]ConsolePolicyEntry),
		RoleAliases: make(map[string]string),
	}
	_ = ps.Load()
	return &Client{
		upstreamBase: strings.TrimRight(upstreamBase, "/"),
		httpClient: &http.Client{
			Timeout: 4 * time.Second,
			Transport: &http.Transport{
				MaxIdleConns:        16,
				MaxIdleConnsPerHost: 16,
				IdleConnTimeout:     30 * time.Second,
			},
		},
		cache:    make(map[string]cacheItem, 64),
		Policies: ps,
	}
}

// Load reads persisted GAP-02 role/protocol policy rules from disk if present.
// Any legacy "users" entries from prior releases are ignored (per-user console_mode is native in 8.4.7).
func (p *PolicyStore) Load() error {
	p.mu.Lock()
	defer p.mu.Unlock()
	var disk struct {
		Roles       map[string]ConsolePolicyEntry `json:"roles"`
		RoleAliases map[string]string             `json:"role_aliases,omitempty"`
	}
	if err := common.ReadJSONFile(p.path, &disk); err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		return err
	}
	if disk.Roles != nil {
		p.Roles = disk.Roles
	}
	if disk.RoleAliases != nil {
		p.RoleAliases = disk.RoleAliases
	}
	return nil
}

func cloneStringMap(src map[string]string) map[string]string {
	dst := make(map[string]string, len(src))
	for k, v := range src {
		dst[k] = v
	}
	return dst
}

func clonePolicyMap(src map[string]ConsolePolicyEntry) map[string]ConsolePolicyEntry {
	dst := make(map[string]ConsolePolicyEntry, len(src))
	for k, v := range src {
		pc := make(map[string]Mode, len(v.Protocols))
		for pk, pv := range v.Protocols {
			pc[pk] = pv
		}
		v.Protocols = pc
		dst[k] = v
	}
	return dst
}

// Save atomically writes role/protocol policy rules to disk from a deep-cloned snapshot.
func (p *PolicyStore) Save() error {
	p.mu.RLock()
	snap := map[string]any{
		"roles": clonePolicyMap(p.Roles),
	}
	if len(p.RoleAliases) > 0 {
		snap["role_aliases"] = cloneStringMap(p.RoleAliases)
	}
	p.mu.RUnlock()
	return common.AtomicWriteJSON(p.path, snap, 0o640)
}

// SetRoleAliases persists numeric role ID -> lowercased role name mappings so non-admin
// /api/auth payloads (which emit numeric "role": "15" without role_name in 8.4.7) match role-name rules.
func (p *PolicyStore) SetRoleAliases(aliases map[string]string) error {
	clean := make(map[string]string, len(aliases)+1)
	clean["0"] = "admin"
	for id, name := range aliases {
		ik := strings.TrimSpace(id)
		nv := strings.ToLower(strings.TrimSpace(name))
		if ik != "" && nv != "" {
			clean[ik] = nv
		}
	}
	p.mu.Lock()
	snap := map[string]any{
		"roles":        clonePolicyMap(p.Roles),
		"role_aliases": clean,
	}
	if err := common.AtomicWriteJSON(p.path, snap, 0o640); err != nil {
		p.mu.Unlock()
		return err
	}
	p.RoleAliases = clean
	p.mu.Unlock()
	return nil
}

// EffectivePolicy resolves role default & per-protocol overrides -> ModeAny.
// The username argument is retained for call-site compatibility; per-user console_mode is native in 8.4.7.
// Numeric role IDs returned by PNETLab 8.4.7 /api/auth (e.g. "15") are resolved via RoleAliases.
func (p *PolicyStore) EffectivePolicy(_ string, role string) ConsolePolicyEntry {
	p.mu.RLock()
	defer p.mu.RUnlock()
	res := ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: make(map[string]Mode),
	}
	rk := strings.ToLower(strings.TrimSpace(role))
	rp, ok := p.Roles[rk]
	if !ok && p.RoleAliases != nil {
		if alias, aok := p.RoleAliases[rk]; aok {
			rp, ok = p.Roles[strings.ToLower(strings.TrimSpace(alias))]
		}
	}
	if ok {
		if ValidMode(rp.Default) {
			res.Default = rp.Default
		}
		for k, v := range rp.Protocols {
			if ValidMode(v) {
				res.Protocols[strings.ToLower(k)] = v
			}
		}
		res.UpdatedBy = rp.UpdatedBy
		res.UpdatedAt = rp.UpdatedAt
	}
	return res
}

// ModeForProtocol computes the effective mode for a specific console protocol.
func (e ConsolePolicyEntry) ModeForProtocol(proto string) Mode {
	if e.Protocols != nil {
		if m, ok := e.Protocols[strings.ToLower(strings.TrimSpace(proto))]; ok && ValidMode(m) && m != ModeAny {
			return m
		}
	}
	if ValidMode(e.Default) {
		return e.Default
	}
	return ModeAny
}

// SetPolicy stores a role-level console policy entry (with optional per-protocol overrides).
// Per-user console_mode is handled natively by PNETLab 8.4.7.
func (p *PolicyStore) SetPolicy(scope, target string, entry ConsolePolicyEntry, actor string) error {
	if scope != "role" {
		return errors.New("policy scope must be 'role' (per-user console_mode is native in PNETLab 8.4.7)")
	}
	target = strings.TrimSpace(target)
	if target == "" || len(target) > 64 {
		return errors.New("invalid policy target")
	}
	if !ValidMode(entry.Default) {
		return errors.New("invalid default mode")
	}
	cleanProtos := make(map[string]Mode)
	for k, v := range entry.Protocols {
		kl := strings.ToLower(strings.TrimSpace(k))
		switch kl {
		case "telnet", "ssh", "vnc", "rdp", "spice", "html5-desktop":
		default:
			return errors.New("unsupported protocol rule: " + kl)
		}
		if !ValidMode(v) {
			return errors.New("invalid mode for protocol: " + kl)
		}
		if v != ModeAny {
			cleanProtos[kl] = v
		}
	}
	entry.Protocols = cleanProtos
	entry.UpdatedBy = actor
	entry.UpdatedAt = time.Now().UTC().Format(time.RFC3339)

	p.mu.Lock()
	rolesClone := clonePolicyMap(p.Roles)
	clearEntry := entry.Default == ModeAny && len(cleanProtos) == 0
	rk := strings.ToLower(target)
	if clearEntry {
		delete(rolesClone, rk)
	} else {
		rolesClone[rk] = entry
	}
	snap := map[string]any{"roles": rolesClone}
	if len(p.RoleAliases) > 0 {
		snap["role_aliases"] = cloneStringMap(p.RoleAliases)
	}
	if err := common.AtomicWriteJSON(p.path, snap, 0o640); err != nil {
		p.mu.Unlock()
		return err
	}
	p.Roles = rolesClone
	p.mu.Unlock()
	return nil
}

// Snapshot returns a deep copy of all configured role/protocol policies for admin inspection.
func (p *PolicyStore) Snapshot() map[string]any {
	p.mu.RLock()
	defer p.mu.RUnlock()
	return map[string]any{
		"roles": clonePolicyMap(p.Roles),
	}
}

func cookieCacheKey(r *http.Request) (string, string) {
	cookieHeader := strings.TrimSpace(r.Header.Get("Cookie"))
	if cookieHeader == "" {
		return "", ""
	}
	if c, err := r.Cookie("token"); err == nil && c.Value != "" {
		sum := sha256.Sum256([]byte(c.Value))
		return hex.EncodeToString(sum[:16]), cookieHeader
	}
	sum := sha256.Sum256([]byte(cookieHeader))
	return hex.EncodeToString(sum[:16]), cookieHeader
}

// ClientIP extracts a normalized client IP string for forwarded requests.
func ClientIP(r *http.Request) string {
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	if err != nil {
		return r.RemoteAddr
	}
	return host
}

// Invalidate evicts the caller's cached auth entry (called on logout).
func (c *Client) Invalidate(r *http.Request) {
	key, _ := cookieCacheKey(r)
	if key == "" {
		return
	}
	c.mu.Lock()
	delete(c.cache, key)
	c.mu.Unlock()
}

// ExtractBearer parses an "Authorization: Bearer <tok>" header value.
func ExtractBearer(r *http.Request) string {
	h := strings.TrimSpace(r.Header.Get("Authorization"))
	if len(h) < 8 || !strings.EqualFold(h[:7], "bearer ") {
		return ""
	}
	return strings.TrimSpace(h[7:])
}

func (c *Client) authHeaderOrCookie(req *http.Request, r *http.Request) {
	if ck := r.Header.Get("Cookie"); ck != "" {
		req.Header.Set("Cookie", ck)
	}
	if authz := r.Header.Get("Authorization"); authz != "" {
		req.Header.Set("Authorization", authz)
	}
}

// AuthenticatePAT verifies a pnl_pat_* Bearer token and returns its UserInfo + PAT Record.
func (c *Client) AuthenticatePAT(r *http.Request) (*UserInfo, *pat.Record, error) {
	raw := ExtractBearer(r)
	if raw == "" || !pat.IsPATv2(raw) {
		return nil, nil, errors.New("no pnl_pat bearer token")
	}
	if c.PATs == nil {
		return nil, nil, errors.New("PAT v2 store unavailable")
	}
	rec, err := c.PATs.Verify(raw)
	if err != nil {
		return nil, nil, err
	}
	return &UserInfo{
		Username: rec.Username,
		Role:     rec.Role,
		Pod:      rec.Pod,
		Folder:   "/",
	}, rec, nil
}

// Authenticate validates incoming pnl_pat_* Bearer token, native 8.4.7 Bearer token (/api/v1/me),
// or session cookie against 127.0.0.1:8024/api/auth.
func (c *Client) Authenticate(r *http.Request) (*UserInfo, error) {
	if raw := ExtractBearer(r); raw != "" {
		if pat.IsPATv2(raw) {
			u, _, err := c.AuthenticatePAT(r)
			return u, err
		}
		sum := sha256.Sum256([]byte("bearer:" + raw))
		key := hex.EncodeToString(sum[:16])
		now := time.Now()
		c.mu.Lock()
		if item, ok := c.cache[key]; ok && now.Before(item.expiresAt) {
			u := item.user
			c.mu.Unlock()
			return &u, nil
		}
		c.mu.Unlock()
		req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+"/api/v1/me", nil)
		if err != nil {
			return nil, err
		}
		req.Header.Set("Authorization", "Bearer "+raw)
		req.Header.Set("X-Forwarded-For", ClientIP(r))
		resp, err := c.httpClient.Do(req)
		if err != nil {
			return nil, err
		}
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			return nil, errors.New("unauthorized bearer token")
		}
		body, err := io.ReadAll(io.LimitReader(resp.Body, 128<<10))
		if err != nil {
			return nil, err
		}
		var u UserInfo
		var wrap struct {
			Data UserInfo `json:"data"`
			User UserInfo `json:"user"`
		}
		_ = json.Unmarshal(body, &u)
		if u.Username == "" {
			_ = json.Unmarshal(body, &wrap)
			if wrap.Data.Username != "" {
				u = wrap.Data
			} else if wrap.User.Username != "" {
				u = wrap.User
			}
		}
		if u.Username == "" {
			return nil, errors.New("invalid bearer auth payload")
		}
		c.mu.Lock()
		if len(c.cache) < maxCacheSize {
			c.cache[key] = cacheItem{user: u, expiresAt: now.Add(cacheTTL)}
		}
		c.mu.Unlock()
		return &u, nil
	}

	key, rawCookie := cookieCacheKey(r)
	if key == "" {
		return nil, errors.New("missing session cookie")
	}
	now := time.Now()
	c.mu.Lock()
	if item, ok := c.cache[key]; ok && now.Before(item.expiresAt) {
		u := item.user
		c.mu.Unlock()
		return &u, nil
	}
	c.mu.Unlock()

	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+"/api/auth", nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Cookie", rawCookie)
	req.Header.Set("X-Forwarded-For", ClientIP(r))

	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, errors.New("unauthorized session")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 256<<10))
	if err != nil {
		return nil, err
	}
	var env struct {
		Data UserInfo `json:"data"`
	}
	if err := json.Unmarshal(body, &env); err != nil || env.Data.Username == "" {
		return nil, errors.New("invalid auth payload")
	}

	c.mu.Lock()
	if len(c.cache) >= maxCacheSize {
		for k, v := range c.cache {
			if now.After(v.expiresAt) || len(c.cache) >= maxCacheSize {
				delete(c.cache, k)
				if len(c.cache) < maxCacheSize {
					break
				}
			}
		}
	}
	c.cache[key] = cacheItem{
		user:      env.Data,
		expiresAt: now.Add(cacheTTL),
	}
	c.mu.Unlock()

	return &env.Data, nil
}

// SyncRoleAliases fetches /users/api.php?action=roles using the caller's admin session
// and persists numeric role ID -> lowercased role name mappings for GAP-02 policy lookups.
func (c *Client) SyncRoleAliases(r *http.Request) error {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+"/users/api.php?action=roles", nil)
	if err != nil {
		return err
	}
	c.authHeaderOrCookie(req, r)
	req.Header.Set("X-Forwarded-For", ClientIP(r))
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return errors.New("upstream roles lookup failed")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return err
	}
	var env struct {
		Data []struct {
			ID   json.RawMessage `json:"id"`
			Name string          `json:"name"`
		} `json:"data"`
	}
	if err := json.Unmarshal(body, &env); err != nil {
		return err
	}
	aliases := make(map[string]string, len(env.Data))
	for _, item := range env.Data {
		var idStr string
		raw := strings.TrimSpace(string(item.ID))
		if len(raw) == 0 || raw == "null" {
			continue
		}
		if raw[0] == '"' {
			_ = json.Unmarshal(item.ID, &idStr)
		} else if n, err := strconv.ParseInt(raw, 10, 64); err == nil {
			idStr = strconv.FormatInt(n, 10)
		}
		if idStr != "" && strings.TrimSpace(item.Name) != "" {
			aliases[idStr] = strings.ToLower(strings.TrimSpace(item.Name))
		}
	}
	return c.Policies.SetRoleAliases(aliases)
}

// FetchLabSession queries upstream /api/labs/session/info on behalf of caller r.
func (c *Client) FetchLabSession(r *http.Request) (*LabSession, error) {
	return FetchUpstreamJSON[LabSession](c, r, "/api/labs/session/info")
}

// FetchSessionNodes queries upstream /api/labs/session/nodes on behalf of caller r.
func (c *Client) FetchSessionNodes(r *http.Request) (map[string]NodeSummary, error) {
	ptr, err := FetchUpstreamJSON[map[string]NodeSummary](c, r, "/api/labs/session/nodes")
	if err != nil {
		return nil, err
	}
	if ptr == nil {
		return map[string]NodeSummary{}, nil
	}
	for id, n := range *ptr {
		if n.ID == "" {
			n.ID = FlexID(id)
			(*ptr)[id] = n
		}
	}
	return *ptr, nil
}

// FetchUpstreamJSON performs an authenticated GET to upstream pnetlab-webd and decodes data.
func FetchUpstreamJSON[T any](c *Client, r *http.Request, path string) (*T, error) {
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, c.upstreamBase+path, nil)
	if err != nil {
		return nil, err
	}
	c.authHeaderOrCookie(req, r)
	req.Header.Set("X-Forwarded-For", ClientIP(r))
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, errors.New("upstream session request failed")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return nil, err
	}
	var env struct {
		Data T `json:"data"`
	}
	if err := json.Unmarshal(body, &env); err != nil {
		return nil, err
	}
	return &env.Data, nil
}

// PostUpstreamJSON relays an authenticated JSON POST to upstream pnetlab-webd.
func (c *Client) PostUpstreamJSON(r *http.Request, path string, payload any) (int, []byte, error) {
	b, err := json.Marshal(payload)
	if err != nil {
		return 0, nil, err
	}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodPost, c.upstreamBase+path, strings.NewReader(string(b)))
	if err != nil {
		return 0, nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	c.authHeaderOrCookie(req, r)
	req.Header.Set("X-Forwarded-For", ClientIP(r))
	resp, err := c.httpClient.Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	respBytes, err := io.ReadAll(io.LimitReader(resp.Body, 2<<20))
	return resp.StatusCode, respBytes, err
}

// IsAdmin checks administrative privilege (in PNETLab 8.4.7 role "0" is Administrator).
func IsAdmin(u *UserInfo) bool {
	if u == nil {
		return false
	}
	role := strings.ToLower(strings.TrimSpace(u.Role))
	return role == "0" || role == "admin" || role == "administrator"
}

// CanEdit checks write permission (admin or editor role).
func CanEdit(u *UserInfo) bool {
	if IsAdmin(u) {
		return true
	}
	if u == nil {
		return false
	}
	role := strings.ToLower(strings.TrimSpace(u.Role))
	return role == "editor"
}

// CanEditSession checks upstream /api/labs/session/permissions edit_lab for non-admin roles.
func (c *Client) CanEditSession(r *http.Request, u *UserInfo) bool {
	if CanEdit(u) {
		return true
	}
	if u == nil {
		return false
	}
	type permData struct {
		EditLab bool `json:"edit_lab"`
	}
	perm, err := FetchUpstreamJSON[permData](c, r, "/api/labs/session/permissions")
	return err == nil && perm != nil && perm.EditLab
}
