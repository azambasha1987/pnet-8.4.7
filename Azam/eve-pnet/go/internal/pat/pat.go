package pat

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"math/big"
	"net/netip"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

const (
	TokenMarker   = "pnl_pat_"
	PrefixLen     = 8
	SecretLen     = 43
	MaxAuditItems = 10000
	MaxTokens     = 2048
	DefaultRPM    = 120
	MaxExpiryDays = 365
	base62Chars   = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
)

// AllScopes defines the canonical granular PAT v2 capability scopes.
var AllScopes = []string{
	"labs:read",
	"labs:write",
	"sessions:read",
	"sessions:exec",
	"cli:read",
	"cli:exec",
	"pcap:read",
	"pcap:write",
	"wireless:read",
	"wireless:write",
	"validation:read",
	"validation:exec",
	"tokens:exchange",
	"events:read",
	"webhooks:write",
	"yaml:export",
	"admin:read",
	"admin:write",
}

var validScopeSet = func() map[string]bool {
	m := make(map[string]bool, len(AllScopes))
	for _, s := range AllScopes {
		m[s] = true
	}
	return m
}()

// Presets provides quick least-privilege scope bundles for the UI and API.
var Presets = map[string][]string{
	"read-only": {"labs:read", "sessions:read", "cli:read", "pcap:read", "wireless:read", "validation:read", "events:read", "yaml:export"},
	"ci-runner": {"labs:read", "sessions:read", "sessions:exec", "cli:read", "cli:exec", "pcap:read", "validation:read", "validation:exec", "events:read", "yaml:export"},
	"netdevops": {"labs:read", "labs:write", "sessions:read", "sessions:exec", "cli:read", "cli:exec", "pcap:read", "pcap:write", "yaml:export", "events:read", "webhooks:write"},
	"mcp-agent": {"labs:read", "labs:write", "sessions:read", "sessions:exec", "cli:read", "cli:exec", "pcap:read", "wireless:read", "wireless:write", "validation:read", "validation:exec", "yaml:export"},
	"wireless-lab": {"labs:read", "sessions:read", "sessions:exec", "wireless:read", "wireless:write", "pcap:read", "pcap:write", "events:read"},
	"full-admin": append([]string(nil), AllScopes...),
}

// Record stores metadata and policy for one PAT v2 token (plaintext secret never stored).
type Record struct {
	ID               string   `json:"id"`
	Prefix           string   `json:"prefix"`
	Hash             string   `json:"hash,omitempty"`
	Name             string   `json:"name"`
	Pod              int      `json:"pod"`
	Username         string   `json:"username"`
	Role             string   `json:"role"`
	Scopes           []string `json:"scopes"`
	LabAllowlist     []string `json:"lab_allowlist,omitempty"`
	AllowedCIDRs     []string `json:"allowed_cidrs,omitempty"`
	RPMLimit         int      `json:"rpm_limit"`
	MaxConcurrentCLI int      `json:"max_concurrent_cli"`
	CreatedAt        int64    `json:"created_at"`
	ExpiresAt        int64    `json:"expires_at"`
	RotatedFromID    string   `json:"rotated_from_id,omitempty"`
	GraceUntil       int64    `json:"grace_until,omitempty"`
	RevokedAt        int64    `json:"revoked_at,omitempty"`
	RevokedBy        string   `json:"revoked_by,omitempty"`
	LastUsedAt       int64    `json:"last_used_at,omitempty"`
	LastUsedIP       string   `json:"last_used_ip,omitempty"`
	LastUsedScope    string   `json:"last_used_scope,omitempty"`
	UseCount         int64    `json:"use_count"`
	Ephemeral        bool     `json:"ephemeral,omitempty"`
}

// PublicView returns a redacted copy of Record safe for API responses.
type PublicView struct {
	Record
	Status           string `json:"status"`
	ExpiresInSeconds int64  `json:"expires_in_seconds"`
	ExpiringSoon     bool   `json:"expiring_soon"`
}

// CreateRequest defines inputs for minting a PAT v2 token.
type CreateRequest struct {
	Name             string   `json:"name"`
	Preset           string   `json:"preset,omitempty"`
	Scopes           []string `json:"scopes,omitempty"`
	LabAllowlist     []string `json:"lab_allowlist,omitempty"`
	AllowedCIDRs     []string `json:"allowed_cidrs,omitempty"`
	ExpiresDays      int      `json:"expires_days"`
	TTLSeconds       int64    `json:"ttl_seconds,omitempty"`
	RPMLimit         int      `json:"rpm_limit,omitempty"`
	MaxConcurrentCLI int      `json:"max_concurrent_cli,omitempty"`
}

// AuditEntry captures one API request made with a PAT v2 token.
type AuditEntry struct {
	Ts        int64  `json:"ts"`
	TokenID   string `json:"token_id"`
	IP        string `json:"ip"`
	Method    string `json:"method"`
	Path      string `json:"path"`
	Scope     string `json:"scope"`
	Status    int    `json:"status"`
	LatencyMs int64  `json:"latency_ms"`
}

// RateStatus reports token-bucket rate limiter state for response headers.
type RateStatus struct {
	Allowed   bool
	Limit     int
	Remaining int
	ResetUnix int64
	RetrySec  int
}

// EvalResult reports the outcome of evaluating a token against a request.
type EvalResult struct {
	Allowed       bool   `json:"allowed"`
	Code          string `json:"code,omitempty"`
	Reason        string `json:"reason,omitempty"`
	RequiredScope string `json:"required_scope,omitempty"`
	HTTPStatus    int    `json:"http_status"`
}

type bucket struct {
	tokens float64
	last   time.Time
}

// Store manages PAT v2 tokens, rate buckets, instant revocation, and audit ring logs.
type Store struct {
	mu          sync.RWMutex
	path        string
	auditPath   string
	pepperPath  string
	pepper      []byte
	tokens      map[string]*Record
	prefixIdx   map[string]string // full prefix -> token id
	buckets     map[string]*bucket
	audit       map[string][]AuditEntry
	nowFn       func() time.Time
	dirtyAudit  bool
	dirtyTokens bool
	stopCh      chan struct{}
	wg          sync.WaitGroup
	closeOnce   sync.Once
}

// NewStore initializes a PAT v2 store backed by atomic JSON files (pure Go, zero CGO).
func NewStore(dataDir string) (*Store, error) {
	if dataDir == "" {
		dataDir = common.DataRoot
	}
	s := &Store{
		path:       filepath.Join(dataDir, "pat-v2.json"),
		auditPath:  filepath.Join(dataDir, "pat-audit.json"),
		pepperPath: filepath.Join(dataDir, "pat-pepper.key"),
		tokens:     make(map[string]*Record),
		prefixIdx:  make(map[string]string),
		buckets:    make(map[string]*bucket),
		audit:      make(map[string][]AuditEntry),
		nowFn:      time.Now,
		stopCh:     make(chan struct{}),
	}
	if err := os.MkdirAll(dataDir, 0o700); err != nil {
		return nil, err
	}
	if err := s.loadOrCreatePepper(); err != nil {
		return nil, err
	}
	_ = s.load()
	s.wg.Add(1)
	go s.flushLoop()
	return s, nil
}

func (s *Store) flushLoop() {
	defer s.wg.Done()
	t := time.NewTicker(5 * time.Second)
	defer t.Stop()
	for {
		select {
		case <-t.C:
			_ = s.Flush()
		case <-s.stopCh:
			return
		}
	}
}

// Flush persists dirty audit and last-used token metadata asynchronously outside the hot request path.
func (s *Store) Flush() error {
	s.mu.Lock()
	defer s.mu.Unlock()
	var firstErr error
	if s.dirtyAudit {
		if err := s.saveAuditLocked(); err != nil && firstErr == nil {
			firstErr = err
		} else if err == nil {
			s.dirtyAudit = false
		}
	}
	if s.dirtyTokens {
		if err := s.saveLocked(); err != nil && firstErr == nil {
			firstErr = err
		} else if err == nil {
			s.dirtyTokens = false
		}
	}
	return firstErr
}

// Close stops the background flush goroutine and synchronously persists any pending dirty state.
func (s *Store) Close() {
	if s == nil {
		return
	}
	s.closeOnce.Do(func() {
		if s.stopCh != nil {
			close(s.stopCh)
		}
		s.wg.Wait()
		_ = s.Flush()
	})
}

// SetClock overrides the store clock (for deterministic tests).
func (s *Store) SetClock(fn func() time.Time) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if fn != nil {
		s.nowFn = fn
	}
}

func (s *Store) loadOrCreatePepper() error {
	if b, err := os.ReadFile(s.pepperPath); err == nil && len(strings.TrimSpace(string(b))) >= 64 {
		raw, derr := hex.DecodeString(strings.TrimSpace(string(b)))
		if derr == nil && len(raw) >= 32 {
			s.pepper = raw
			return nil
		}
	}
	key := make([]byte, 32)
	if _, err := rand.Read(key); err != nil {
		return err
	}
	if err := common.AtomicWriteFile(s.pepperPath, []byte(hex.EncodeToString(key)+"\n"), 0o600); err != nil {
		return err
	}
	s.pepper = key
	return nil
}

func (s *Store) load() error {
	var disk struct {
		Tokens []*Record `json:"tokens"`
	}
	if err := common.ReadJSONFile(s.path, &disk); err == nil {
		for _, rec := range disk.Tokens {
			if rec != nil && rec.ID != "" && rec.Prefix != "" {
				s.tokens[rec.ID] = rec
				s.prefixIdx[rec.Prefix] = rec.ID
			}
		}
	}
	var adisk map[string][]AuditEntry
	if err := common.ReadJSONFile(s.auditPath, &adisk); err == nil && adisk != nil {
		s.audit = adisk
	}
	return nil
}

func (s *Store) saveLocked() error {
	list := make([]*Record, 0, len(s.tokens))
	for _, rec := range s.tokens {
		list = append(list, rec)
	}
	sort.Slice(list, func(i, j int) bool { return list[i].CreatedAt > list[j].CreatedAt })
	return common.AtomicWriteJSON(s.path, map[string]any{"tokens": list}, 0o600)
}

func (s *Store) saveAuditLocked() error {
	return common.AtomicWriteJSON(s.auditPath, s.audit, 0o600)
}

func (s *Store) hashSecret(plaintext string) string {
	mac := hmac.New(sha256.New, s.pepper)
	mac.Write([]byte(plaintext))
	return hex.EncodeToString(mac.Sum(nil))
}

func randBase62(n int) (string, error) {
	max := big.NewInt(int64(len(base62Chars)))
	out := make([]byte, n)
	for i := 0; i < n; i++ {
		num, err := rand.Int(rand.Reader, max)
		if err != nil {
			return "", err
		}
		out[i] = base62Chars[num.Int64()]
	}
	return string(out), nil
}

// IsPATv2 returns true if raw looks like a pnl_pat_* token.
func IsPATv2(raw string) bool {
	return strings.HasPrefix(strings.TrimSpace(raw), TokenMarker)
}

func normalizeScopes(scopes []string, preset string) ([]string, error) {
	if len(scopes) == 0 && preset != "" {
		ps, ok := Presets[strings.ToLower(strings.TrimSpace(preset))]
		if !ok {
			return nil, errors.New("unknown preset: " + preset)
		}
		scopes = ps
	}
	if len(scopes) == 0 {
		return nil, errors.New("at least one scope or preset is required")
	}
	seen := make(map[string]bool, len(scopes))
	out := make([]string, 0, len(scopes))
	for _, sc := range scopes {
		sc = strings.ToLower(strings.TrimSpace(sc))
		if !validScopeSet[sc] {
			return nil, errors.New("invalid scope: " + sc)
		}
		if !seen[sc] {
			seen[sc] = true
			out = append(out, sc)
		}
	}
	sort.Strings(out)
	return out, nil
}

func validateCIDRs(cidrs []string) ([]string, error) {
	out := make([]string, 0, len(cidrs))
	for _, c := range cidrs {
		c = strings.TrimSpace(c)
		if c == "" {
			continue
		}
		if !strings.Contains(c, "/") {
			addr, err := netip.ParseAddr(c)
			if err != nil {
				return nil, fmt.Errorf("invalid IP/CIDR %q", c)
			}
			bits := 32
			if addr.Is6() {
				bits = 128
			}
			c = fmt.Sprintf("%s/%d", addr.Unmap().String(), bits)
		}
		pfx, err := netip.ParsePrefix(c)
		if err != nil {
			return nil, fmt.Errorf("invalid CIDR %q", c)
		}
		out = append(out, pfx.Masked().String())
	}
	return out, nil
}

func normalizeLabAllowlist(items []string) ([]string, error) {
	out := make([]string, 0, len(items))
	for _, raw := range items {
		it := strings.TrimSpace(raw)
		if it == "" {
			continue
		}
		if len(it) > 256 || strings.Contains(it, "..") || strings.ContainsRune(it, 0) {
			return nil, fmt.Errorf("invalid lab allowlist entry %q", it)
		}
		if strings.HasPrefix(it, "uuid:") {
			id := strings.TrimPrefix(it, "uuid:")
			if !common.ValidUUID(id) {
				return nil, fmt.Errorf("invalid lab UUID %q", id)
			}
			out = append(out, "uuid:"+strings.ToLower(id))
			continue
		}
		if !strings.HasPrefix(it, "/") {
			it = "/" + it
		}
		out = append(out, path.Clean(it))
	}
	return out, nil
}

func (s *Store) statusOf(rec *Record, now int64) (string, int64, bool) {
	if rec.RevokedAt > 0 {
		return "revoked", 0, false
	}
	effectiveExp := rec.ExpiresAt
	if rec.GraceUntil > 0 && rec.GraceUntil < effectiveExp {
		effectiveExp = rec.GraceUntil
	}
	rem := effectiveExp - now
	if rem <= 0 {
		return "expired", 0, false
	}
	if rec.GraceUntil > 0 {
		return "grace", rem, true
	}
	soon := rem <= 14*86400
	return "active", rem, soon
}

func (s *Store) toPublic(rec *Record, now int64) PublicView {
	cp := *rec
	cp.Hash = ""
	cp.Scopes = append([]string(nil), rec.Scopes...)
	cp.LabAllowlist = append([]string(nil), rec.LabAllowlist...)
	cp.AllowedCIDRs = append([]string(nil), rec.AllowedCIDRs...)
	st, rem, soon := s.statusOf(rec, now)
	return PublicView{
		Record:           cp,
		Status:           st,
		ExpiresInSeconds: rem,
		ExpiringSoon:     soon,
	}
}

// Create mints a new PAT v2 token and returns its redacted view plus one-time plaintext token.
func (s *Store) Create(username, role string, pod int, isAdmin bool, req CreateRequest) (PublicView, string, error) {
	name := strings.TrimSpace(req.Name)
	if name == "" || len(name) > 80 {
		return PublicView{}, "", errors.New("token name must be 1..80 characters")
	}
	scopes, err := normalizeScopes(req.Scopes, req.Preset)
	if err != nil {
		return PublicView{}, "", err
	}
	if !isAdmin {
		for _, sc := range scopes {
			if sc == "admin:read" || sc == "admin:write" {
				return PublicView{}, "", errors.New("non-admin users cannot mint admin-scoped tokens")
			}
		}
	}
	cidrs, err := validateCIDRs(req.AllowedCIDRs)
	if err != nil {
		return PublicView{}, "", err
	}
	labs, err := normalizeLabAllowlist(req.LabAllowlist)
	if err != nil {
		return PublicView{}, "", err
	}
	ttl := req.TTLSeconds
	if ttl <= 0 {
		days := req.ExpiresDays
		if days == 0 {
			days = 90
		}
		if days < 1 || days > MaxExpiryDays {
			return PublicView{}, "", fmt.Errorf("expires_days must be 1..%d", MaxExpiryDays)
		}
		ttl = int64(days) * 86400
	} else if ttl < 60 || ttl > int64(MaxExpiryDays)*86400 {
		return PublicView{}, "", errors.New("ttl_seconds out of bounds")
	}
	rpm := req.RPMLimit
	if rpm <= 0 {
		rpm = DefaultRPM
	}
	if rpm > 10000 {
		rpm = 10000
	}
	maxCLI := req.MaxConcurrentCLI
	if maxCLI <= 0 {
		maxCLI = 8
	}
	if maxCLI > 64 {
		maxCLI = 64
	}
	return s.mintLocked(name, username, role, pod, scopes, labs, cidrs, rpm, maxCLI, ttl, "", req.TTLSeconds > 0 && req.TTLSeconds <= 3600)
}

func (s *Store) mintLocked(name, username, role string, pod int, scopes, labs, cidrs []string, rpm, maxCLI int, ttlSec int64, rotatedFrom string, ephemeral bool) (PublicView, string, error) {
	pfxPart, err := randBase62(PrefixLen)
	if err != nil {
		return PublicView{}, "", err
	}
	secPart, err := randBase62(SecretLen)
	if err != nil {
		return PublicView{}, "", err
	}
	prefix := TokenMarker + pfxPart
	plaintext := prefix + "_" + secPart
	id := "tok_" + common.RandomHex(8)

	s.mu.Lock()
	defer s.mu.Unlock()
	if len(s.tokens) >= MaxTokens {
		return PublicView{}, "", errors.New("maximum token limit reached")
	}
	now := s.nowFn().Unix()
	rec := &Record{
		ID:               id,
		Prefix:           prefix,
		Hash:             s.hashSecret(plaintext),
		Name:             name,
		Pod:              pod,
		Username:         username,
		Role:             role,
		Scopes:           scopes,
		LabAllowlist:     labs,
		AllowedCIDRs:     cidrs,
		RPMLimit:         rpm,
		MaxConcurrentCLI: maxCLI,
		CreatedAt:        now,
		ExpiresAt:        now + ttlSec,
		RotatedFromID:    rotatedFrom,
		Ephemeral:        ephemeral,
	}
	s.tokens[id] = rec
	s.prefixIdx[prefix] = id
	if err := s.saveLocked(); err != nil {
		delete(s.tokens, id)
		delete(s.prefixIdx, prefix)
		return PublicView{}, "", err
	}
	return s.toPublic(rec, now), plaintext, nil
}

// List returns visible tokens (filtered to caller unless all && isAdmin).
func (s *Store) List(username string, isAdmin, all bool, statusFilter string) []PublicView {
	s.mu.RLock()
	defer s.mu.RUnlock()
	now := s.nowFn().Unix()
	wantStatus := strings.ToLower(strings.TrimSpace(statusFilter))
	out := make([]PublicView, 0, len(s.tokens))
	for _, rec := range s.tokens {
		if !(isAdmin && all) && rec.Username != username {
			continue
		}
		pv := s.toPublic(rec, now)
		if wantStatus != "" {
			if wantStatus == "expiring" && !pv.ExpiringSoon {
				continue
			} else if wantStatus != "expiring" && pv.Status != wantStatus {
				continue
			}
		}
		out = append(out, pv)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt > out[j].CreatedAt })
	return out
}

// Get returns a single redacted token record if caller owns it or is admin.
func (s *Store) Get(id, username string, isAdmin bool) (PublicView, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	rec, ok := s.tokens[strings.TrimSpace(id)]
	if !ok || (!isAdmin && rec.Username != username) {
		return PublicView{}, false
	}
	return s.toPublic(rec, s.nowFn().Unix()), true
}

// Rotate mints a replacement token and sets grace_until on the old token for zero-downtime rollover.
func (s *Store) Rotate(id, username string, isAdmin bool, graceHours int) (PublicView, PublicView, string, error) {
	if graceHours <= 0 {
		graceHours = 24
	}
	if graceHours > 168 {
		graceHours = 168
	}
	s.mu.Lock()
	old, ok := s.tokens[strings.TrimSpace(id)]
	if !ok || (!isAdmin && old.Username != username) {
		s.mu.Unlock()
		return PublicView{}, PublicView{}, "", os.ErrNotExist
	}
	now := s.nowFn().Unix()
	if old.RevokedAt > 0 {
		s.mu.Unlock()
		return PublicView{}, PublicView{}, "", errors.New("cannot rotate a revoked token")
	}
	ttl := old.ExpiresAt - old.CreatedAt
	if ttl < 3600 {
		ttl = 90 * 86400
	}
	scopes := append([]string(nil), old.Scopes...)
	labs := append([]string(nil), old.LabAllowlist...)
	cidrs := append([]string(nil), old.AllowedCIDRs...)
	name, user, role, pod, rpm, maxCLI := old.Name, old.Username, old.Role, old.Pod, old.RPMLimit, old.MaxConcurrentCLI
	oldID := old.ID
	s.mu.Unlock()

	newPV, plaintext, err := s.mintLocked(name, user, role, pod, scopes, labs, cidrs, rpm, maxCLI, ttl, oldID, false)
	if err != nil {
		return PublicView{}, PublicView{}, "", err
	}

	s.mu.Lock()
	if cur, exists := s.tokens[oldID]; exists {
		graceEnd := now + int64(graceHours)*3600
		if graceEnd > cur.ExpiresAt {
			graceEnd = cur.ExpiresAt
		}
		cur.GraceUntil = graceEnd
		_ = s.saveLocked()
		oldPV := s.toPublic(cur, now)
		s.mu.Unlock()
		return newPV, oldPV, plaintext, nil
	}
	s.mu.Unlock()
	return newPV, PublicView{}, plaintext, nil
}

// Exchange mints a short-TTL (5..60m) child token strictly bounded to a subset of the parent's policy.
func (s *Store) Exchange(parent *Record, req CreateRequest) (PublicView, string, error) {
	if parent == nil {
		return PublicView{}, "", errors.New("parent token required")
	}
	if !hasScope(parent.Scopes, "tokens:exchange") {
		return PublicView{}, "", errors.New("parent token lacks tokens:exchange scope")
	}
	ttl := req.TTLSeconds
	if ttl <= 0 {
		ttl = 900
	}
	if ttl < 300 || ttl > 3600 {
		return PublicView{}, "", errors.New("exchanged token ttl_seconds must be 300..3600")
	}
	reqScopes, err := normalizeScopes(req.Scopes, req.Preset)
	if err != nil {
		return PublicView{}, "", err
	}
	for _, sc := range reqScopes {
		if !hasScope(parent.Scopes, sc) {
			return PublicView{}, "", fmt.Errorf("cannot escalate scope %q beyond parent token", sc)
		}
	}
	labs, err := normalizeLabAllowlist(req.LabAllowlist)
	if err != nil {
		return PublicView{}, "", err
	}
	if len(parent.LabAllowlist) > 0 {
		if len(labs) == 0 {
			labs = append([]string(nil), parent.LabAllowlist...)
		} else {
			for _, l := range labs {
				if !MatchLabAllowlist(parent.LabAllowlist, l) {
					return PublicView{}, "", fmt.Errorf("lab %q escapes parent token allowlist", l)
				}
			}
		}
	}
	cidrs, err := validateCIDRs(req.AllowedCIDRs)
	if err != nil {
		return PublicView{}, "", err
	}
	if len(cidrs) == 0 {
		cidrs = append([]string(nil), parent.AllowedCIDRs...)
	}
	name := strings.TrimSpace(req.Name)
	if name == "" {
		name = parent.Name + "-child"
	}
	return s.mintLocked(name, parent.Username, parent.Role, parent.Pod, reqScopes, labs, cidrs, parent.RPMLimit, parent.MaxConcurrentCLI, ttl, parent.ID, true)
}

// Revoke immediately invalidates a token (sub-millisecond in-memory eviction).
func (s *Store) Revoke(id, actor string, isAdmin bool) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	rec, ok := s.tokens[strings.TrimSpace(id)]
	if !ok || (!isAdmin && rec.Username != actor) {
		return os.ErrNotExist
	}
	rec.RevokedAt = s.nowFn().Unix()
	rec.RevokedBy = actor
	delete(s.buckets, rec.ID)
	return s.saveLocked()
}

// Verify authenticates a raw plaintext pnl_pat_* token and returns a copy of its Record.
func (s *Store) Verify(plaintext string) (*Record, error) {
	raw := strings.TrimSpace(plaintext)
	if !IsPATv2(raw) {
		return nil, errors.New("not a pnl_pat token")
	}
	// Expected: pnl_pat_<8>_<43>
	rest := strings.TrimPrefix(raw, TokenMarker)
	idx := strings.IndexByte(rest, '_')
	if idx != PrefixLen || len(rest)-idx-1 != SecretLen {
		return nil, errors.New("malformed token format")
	}
	prefix := TokenMarker + rest[:idx]

	s.mu.RLock()
	id, ok := s.prefixIdx[prefix]
	if !ok {
		s.mu.RUnlock()
		return nil, errors.New("token not found")
	}
	rec := s.tokens[id]
	if rec == nil {
		s.mu.RUnlock()
		return nil, errors.New("token not found")
	}
	storedHash, err := hex.DecodeString(rec.Hash)
	now := s.nowFn().Unix()
	st, _, _ := s.statusOf(rec, now)
	cp := *rec
	cp.Scopes = append([]string(nil), rec.Scopes...)
	cp.LabAllowlist = append([]string(nil), rec.LabAllowlist...)
	cp.AllowedCIDRs = append([]string(nil), rec.AllowedCIDRs...)
	s.mu.RUnlock()

	if err != nil {
		return nil, errors.New("token hash corrupt")
	}
	candHash, _ := hex.DecodeString(s.hashSecret(raw))
	if !hmac.Equal(storedHash, candHash) {
		return nil, errors.New("invalid token signature")
	}
	if st == "revoked" {
		return nil, errors.New("token revoked")
	}
	if st == "expired" {
		return nil, errors.New("token expired")
	}
	return &cp, nil
}

// EvaluateByID runs a dry-run policy evaluation for a stored token ID (owner or admin cookie).
func (s *Store) EvaluateByID(id, username string, isAdmin bool, method, reqPath, labPath, clientIP string) (EvalResult, bool) {
	s.mu.RLock()
	rec, ok := s.tokens[strings.TrimSpace(id)]
	if !ok || (!isAdmin && rec.Username != username) {
		s.mu.RUnlock()
		return EvalResult{}, false
	}
	cp := *rec
	cp.Scopes = append([]string(nil), rec.Scopes...)
	cp.LabAllowlist = append([]string(nil), rec.LabAllowlist...)
	cp.AllowedCIDRs = append([]string(nil), rec.AllowedCIDRs...)
	s.mu.RUnlock()
	return s.Evaluate(&cp, method, reqPath, labPath, clientIP), true
}

// Evaluate checks scope, IP CIDR, and optional lab path/UUID against a verified record.
func (s *Store) Evaluate(rec *Record, method, reqPath, labPath, clientIP string) EvalResult {
	reqScope := RequiredScope(method, reqPath)
	if !MatchCIDR(rec.AllowedCIDRs, clientIP) {
		return EvalResult{Allowed: false, Code: "ip_not_allowed", Reason: "source IP outside token allowed_cidrs", RequiredScope: reqScope, HTTPStatus: 403}
	}
	if reqScope != "" && !hasScope(rec.Scopes, reqScope) {
		// admin:write implies all admin/non-admin scopes? Keep explicit least privilege except admin:write -> admin:read
		if !(reqScope == "admin:read" && hasScope(rec.Scopes, "admin:write")) &&
			!(strings.HasSuffix(reqScope, ":read") && hasScope(rec.Scopes, strings.TrimSuffix(reqScope, ":read")+":write")) &&
			!(reqScope == "cli:read" && hasScope(rec.Scopes, "cli:exec")) &&
			!(reqScope == "sessions:read" && hasScope(rec.Scopes, "sessions:exec")) &&
			!(reqScope == "validation:read" && hasScope(rec.Scopes, "validation:exec")) {
			return EvalResult{Allowed: false, Code: "insufficient_scope", Reason: "missing required scope " + reqScope, RequiredScope: reqScope, HTTPStatus: 403}
		}
	}
	if labPath != "" && len(rec.LabAllowlist) > 0 && !MatchLabAllowlist(rec.LabAllowlist, labPath) {
		return EvalResult{Allowed: false, Code: "lab_not_allowed", Reason: "lab outside token lab_allowlist", RequiredScope: reqScope, HTTPStatus: 403}
	}
	return EvalResult{Allowed: true, RequiredScope: reqScope, HTTPStatus: 200}
}

// AllowRate consumes one token from the per-token RPM bucket.
func (s *Store) AllowRate(rec *Record) RateStatus {
	limit := rec.RPMLimit
	if limit <= 0 {
		limit = DefaultRPM
	}
	now := s.nowFn()
	ratePerSec := float64(limit) / 60.0
	s.mu.Lock()
	defer s.mu.Unlock()
	b, ok := s.buckets[rec.ID]
	if !ok {
		b = &bucket{tokens: float64(limit), last: now}
		s.buckets[rec.ID] = b
	}
	elapsed := now.Sub(b.last).Seconds()
	if elapsed > 0 {
		b.tokens += elapsed * ratePerSec
		if b.tokens > float64(limit) {
			b.tokens = float64(limit)
		}
		b.last = now
	}
	reset := now.Add(60 * time.Second).Unix()
	if b.tokens < 1.0 {
		retry := int((1.0-b.tokens)/ratePerSec) + 1
		if retry < 1 {
			retry = 1
		}
		return RateStatus{Allowed: false, Limit: limit, Remaining: 0, ResetUnix: reset, RetrySec: retry}
	}
	b.tokens -= 1.0
	return RateStatus{Allowed: true, Limit: limit, Remaining: int(b.tokens), ResetUnix: reset}
}

// RecordAudit logs one token request and updates last-used counters (capped at MaxAuditItems/token).
// Disk persistence is coalesced via Flush()/background ticker/Close() so hot requests never block on I/O.
func (s *Store) RecordAudit(tokenID, ip, method, reqPath, scope string, status int, latencyMs int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.nowFn().Unix()
	if rec, ok := s.tokens[tokenID]; ok {
		rec.LastUsedAt = now
		rec.LastUsedIP = ip
		rec.LastUsedScope = scope
		rec.UseCount++
		s.dirtyTokens = true
	}
	arr := append(s.audit[tokenID], AuditEntry{
		Ts:        now,
		TokenID:   tokenID,
		IP:        ip,
		Method:    method,
		Path:      reqPath,
		Scope:     scope,
		Status:    status,
		LatencyMs: latencyMs,
	})
	if len(arr) > MaxAuditItems {
		arr = arr[len(arr)-MaxAuditItems:]
	}
	s.audit[tokenID] = arr
	s.dirtyAudit = true
}

// AuditList returns the newest audit entries for a token (admin or owner only).
func (s *Store) AuditList(id, username string, isAdmin bool, limit int) ([]AuditEntry, bool) {
	if limit <= 0 || limit > 1000 {
		limit = 100
	}
	s.mu.RLock()
	defer s.mu.RUnlock()
	rec, ok := s.tokens[strings.TrimSpace(id)]
	if !ok || (!isAdmin && rec.Username != username) {
		return nil, false
	}
	arr := s.audit[rec.ID]
	if len(arr) == 0 {
		return []AuditEntry{}, true
	}
	start := len(arr) - limit
	if start < 0 {
		start = 0
	}
	out := make([]AuditEntry, 0, len(arr)-start)
	for i := len(arr) - 1; i >= start; i-- {
		out = append(out, arr[i])
	}
	return out, true
}

func hasScope(scopes []string, want string) bool {
	for _, s := range scopes {
		if s == want {
			return true
		}
	}
	return false
}

// MatchCIDR verifies clientIP matches at least one allowed CIDR (empty allowlist allows all).
func MatchCIDR(allow []string, clientIP string) bool {
	if len(allow) == 0 {
		return true
	}
	addr, err := netip.ParseAddr(strings.TrimSpace(clientIP))
	if err != nil {
		return false
	}
	addr = addr.Unmap()
	for _, raw := range allow {
		pfx, err := netip.ParsePrefix(raw)
		if err == nil && pfx.Contains(addr) {
			return true
		}
	}
	return false
}

// MatchLabAllowlist matches a lab path or uuid:<id> against allowlist globs.
func MatchLabAllowlist(allow []string, labTarget string) bool {
	if len(allow) == 0 {
		return true
	}
	t := strings.TrimSpace(labTarget)
	if strings.HasPrefix(t, "uuid:") {
		tLow := strings.ToLower(t)
		for _, a := range allow {
			if strings.ToLower(a) == tLow {
				return true
			}
		}
		return false
	}
	if !strings.HasPrefix(t, "/") {
		t = "/" + t
	}
	t = path.Clean(t)
	for _, a := range allow {
		if strings.HasPrefix(a, "uuid:") {
			continue
		}
		if strings.HasSuffix(a, "/*") {
			base := strings.TrimSuffix(a, "/*")
			if base == "" || t == base || strings.HasPrefix(t, base+"/") {
				return true
			}
		}
		if ok, err := path.Match(a, t); err == nil && ok {
			return true
		}
		if a == t {
			return true
		}
	}
	return false
}

// RequiredScope maps any PNetLab HTTP method + path to its least-privilege PAT v2 scope.
func RequiredScope(method, p string) string {
	m := strings.ToUpper(strings.TrimSpace(method))
	isWrite := m == "POST" || m == "PUT" || m == "PATCH" || m == "DELETE"
	lp := strings.ToLower(strings.TrimSpace(p))

	switch {
	case lp == "/api/v2/openapi.json" || lp == "/api/v1/openapi.json" || lp == "/api/health" || lp == "/api/v1/health" || lp == "/api/ext/health":
		return ""
	case lp == "/api/v2/tokens/exchange":
		return "tokens:exchange"
	case strings.HasPrefix(lp, "/api/v2/tokens") || strings.HasPrefix(lp, "/api/tokens"):
		if isWrite {
			return "admin:write"
		}
		return "admin:read"
	case strings.HasPrefix(lp, "/api/v2/events"):
		return "events:read"
	case strings.HasPrefix(lp, "/api/v2/webhooks"):
		if isWrite {
			return "webhooks:write"
		}
		return "admin:read"
	case strings.HasPrefix(lp, "/api/v2/wireless") || strings.HasPrefix(lp, "/pnq-wifi"):
		if isWrite {
			return "wireless:write"
		}
		return "wireless:read"
	case strings.Contains(lp, "/capture/") || strings.Contains(lp, "/pcap") || strings.HasPrefix(lp, "/api/ext/bpf/") || strings.HasPrefix(lp, "/pnq-linkwatch") || strings.HasPrefix(lp, "/pnq-prototrace"):
		if isWrite {
			return "pcap:write"
		}
		return "pcap:read"
	case strings.Contains(lp, "/cli"):
		if isWrite {
			return "cli:exec"
		}
		return "cli:read"
	case strings.Contains(lp, "/validation"):
		if isWrite {
			return "validation:exec"
		}
		return "validation:read"
	case strings.Contains(lp, "/export") && strings.Contains(lp, "yaml"):
		return "yaml:export"
	case strings.HasPrefix(lp, "/api/v2/labs") || strings.HasPrefix(lp, "/api/v1/labs") || strings.HasPrefix(lp, "/api/labs/export") || strings.HasPrefix(lp, "/api/export") || strings.HasPrefix(lp, "/api/import"):
		if isWrite && !strings.HasSuffix(lp, "/size") && !strings.HasSuffix(lp, "/export") && !strings.Contains(lp, "/export?") && !strings.HasSuffix(lp, "/export-all") {
			return "labs:write"
		}
		if strings.HasSuffix(lp, "/export") || strings.HasSuffix(lp, "/export-all") {
			return "yaml:export"
		}
		return "labs:read"
	case strings.HasPrefix(lp, "/api/v2/sessions") || strings.HasPrefix(lp, "/api/v1/sessions") || strings.HasPrefix(lp, "/api/labs/session"):
		if isWrite {
			return "sessions:exec"
		}
		return "sessions:read"
	case strings.HasPrefix(lp, "/api/v2/jobs"):
		if isWrite {
			return "cli:exec"
		}
		return "cli:read"
	case strings.HasPrefix(lp, "/pnq-overlay") || strings.HasPrefix(lp, "/pnq-bgppath") || strings.HasPrefix(lp, "/pnq-linkstats") || strings.HasPrefix(lp, "/pnq-nodestats") || strings.HasPrefix(lp, "/pnq-telemetry") || strings.HasPrefix(lp, "/pnq-roce") || strings.HasPrefix(lp, "/pnq-placements"):
		return "sessions:read"
	case strings.HasPrefix(lp, "/api/ext/users") || strings.HasPrefix(lp, "/api/ext/subnets") || strings.HasPrefix(lp, "/api/ext/docker") || strings.HasPrefix(lp, "/cluster/") || strings.HasPrefix(lp, "/status/") || strings.HasPrefix(lp, "/users/") || strings.HasPrefix(lp, "/pki/") || strings.HasPrefix(lp, "/mcp/api.php") || strings.HasPrefix(lp, "/api/admin/"):
		if isWrite {
			return "admin:write"
		}
		return "admin:read"
	case strings.HasPrefix(lp, "/api/ext/"):
		if isWrite {
			return "labs:write"
		}
		return "labs:read"
	case lp == "/mcp" || strings.HasPrefix(lp, "/mcp/"):
		return "sessions:exec"
	default:
		if isWrite {
			return "labs:write"
		}
		return "labs:read"
	}
}
