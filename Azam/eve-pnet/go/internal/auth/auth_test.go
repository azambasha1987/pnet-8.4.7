package auth

import (
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"testing"
)

func TestPolicyHierarchy(t *testing.T) {
	ps := &PolicyStore{
		path:  filepath.Join(t.TempDir(), "policy.json"),
		Roles: make(map[string]ConsolePolicyEntry),
	}
	if err := ps.SetPolicy("role", "editor", ConsolePolicyEntry{
		Default:   ModeHTML5,
		Protocols: map[string]Mode{"vnc": ModeNative},
	}, "admin"); err != nil {
		t.Fatalf("SetPolicy role failed: %v", err)
	}
	// Per-user scope is rejected because PNETLab 8.4.7 handles per-user console_mode natively.
	if err := ps.SetPolicy("user", "alice", ConsolePolicyEntry{
		Default:   ModeNative,
		Protocols: map[string]Mode{"telnet": ModeHTML5},
	}, "admin"); err == nil {
		t.Fatal("expected per-user scope rejection on 8.4.7")
	}

	eff := ps.EffectivePolicy("alice", "editor")
	if eff.ModeForProtocol("telnet") != ModeHTML5 {
		t.Fatalf("expected inherited role default telnet=html5, got %s", eff.ModeForProtocol("telnet"))
	}
	if eff.ModeForProtocol("vnc") != ModeNative {
		t.Fatalf("expected role protocol override vnc=native, got %s", eff.ModeForProtocol("vnc"))
	}
	if ps.SetPolicy("role", "editor", ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: map[string]Mode{"badproto": ModeHTML5},
	}, "admin") == nil {
		t.Fatal("expected unsupported protocol rejection")
	}
	if err := ps.SetPolicy("role", "viewer", ConsolePolicyEntry{
		Default: ModeAny,
		Protocols: map[string]Mode{
			"ssh":           ModeHTML5,
			"spice":         ModeNative,
			"html5-desktop": ModeHTML5,
		},
	}, "admin"); err != nil {
		t.Fatalf("SetPolicy viewer extended protocols failed: %v", err)
	}
	veff := ps.EffectivePolicy("bob", "viewer")
	if veff.ModeForProtocol("ssh") != ModeHTML5 || veff.ModeForProtocol("spice") != ModeNative || veff.ModeForProtocol("html5-desktop") != ModeHTML5 {
		t.Fatalf("unexpected viewer protocol modes: %+v", veff)
	}
	// Resetting default=any with all protocols=any must delete the entry instead of storing a tombstone.
	if err := ps.SetPolicy("role", "viewer", ConsolePolicyEntry{
		Default:   ModeAny,
		Protocols: map[string]Mode{"ssh": ModeAny, "spice": ModeAny, "html5-desktop": ModeAny},
	}, "admin"); err != nil {
		t.Fatalf("clear viewer policy failed: %v", err)
	}
	if _, exists := ps.Roles["viewer"]; exists {
		t.Fatal("expected cleared role entry to be deleted from Roles map")
	}

	// Verify numeric role ID emitted by PNETLab 8.4.7 /api/auth resolves via persisted RoleAliases.
	if err := ps.SetRoleAliases(map[string]string{"15": "Editor"}); err != nil {
		t.Fatalf("SetRoleAliases failed: %v", err)
	}
	numEff := ps.EffectivePolicy("alice", "15")
	if numEff.ModeForProtocol("telnet") != ModeHTML5 || numEff.ModeForProtocol("vnc") != ModeNative {
		t.Fatalf("expected numeric role 15 -> editor policy, got %+v", numEff)
	}
	// Reload from disk and verify RoleAliases survived persistence.
	reloaded := &PolicyStore{path: ps.path, Roles: make(map[string]ConsolePolicyEntry)}
	if err := reloaded.Load(); err != nil {
		t.Fatalf("Reload failed: %v", err)
	}
	if reloaded.EffectivePolicy("alice", "15").ModeForProtocol("telnet") != ModeHTML5 {
		t.Fatal("expected reloaded RoleAliases to match numeric role 15")
	}
}

func TestAuthenticateTTLAndBoundedCache(t *testing.T) {
	hits := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"code":200,"data":{"username":"admin","role":"admin","pod":0,"html5":1}}`))
	}))
	defer srv.Close()

	c := NewClient(srv.URL, filepath.Join(t.TempDir(), "policy.json"))
	req := httptest.NewRequest(http.MethodGet, "/api/ext/logicalmap", nil)
	req.Header.Set("Cookie", "token=abc123")

	for i := 0; i < 3; i++ {
		u, err := c.Authenticate(req)
		if err != nil || u.Username != "admin" {
			t.Fatalf("Authenticate attempt %d failed: %v", i, err)
		}
	}
	if !IsAdmin(&UserInfo{Username: "admin", Role: "0"}) || !CanEdit(&UserInfo{Username: "admin", Role: "0"}) {
		t.Fatal("expected PNETLab 8.4.7 role '0' to have admin and edit privileges")
	}
	if IsAdmin(&UserInfo{Username: "guest", Role: "readonly"}) || CanEdit(&UserInfo{Username: "guest", Role: "readonly"}) {
		t.Fatal("readonly user must not have admin/edit privileges")
	}
	if hits != 1 {
		t.Fatalf("expected cached /api/auth lookup (1 upstream hit), got %d", hits)
	}
}
