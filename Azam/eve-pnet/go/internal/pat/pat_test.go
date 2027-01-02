package pat

import (
	"strings"
	"testing"
	"time"
)

func TestPATLifecycleAndSecurity(t *testing.T) {
	dir := t.TempDir()
	st, err := NewStore(dir)
	if err != nil {
		t.Fatalf("NewStore: %v", err)
	}
	baseTime := time.Unix(1800000000, 0)
	st.SetClock(func() time.Time { return baseTime })

	pv, plaintext, err := st.Create("alice", "1", 2, false, CreateRequest{
		Name:         "ci-test",
		Scopes:       []string{"labs:read", "cli:read", "tokens:exchange"},
		LabAllowlist: []string{"/CI/*", "uuid:11111111-2222-3333-4444-555555555555"},
		AllowedCIDRs: []string{"10.10.0.0/16", "192.168.1.50"},
		ExpiresDays:  30,
		RPMLimit:     2,
	})
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	if !strings.HasPrefix(plaintext, TokenMarker) || len(plaintext) != len(TokenMarker)+PrefixLen+1+SecretLen {
		t.Fatalf("unexpected token format: %q (len=%d)", plaintext, len(plaintext))
	}
	if pv.Hash != "" {
		t.Fatal("public view leaked hash")
	}

	// Non-admin cannot mint admin scope.
	if _, _, err := st.Create("alice", "1", 2, false, CreateRequest{Name: "esc", Scopes: []string{"admin:write"}, ExpiresDays: 7}); err == nil {
		t.Fatal("expected non-admin admin:write mint to fail")
	}

	rec, err := st.Verify(plaintext)
	if err != nil {
		t.Fatalf("Verify: %v", err)
	}

	// Scope + CIDR + Lab allowlist checks.
	if ev := st.Evaluate(rec, "GET", "/api/v2/labs", "/CI/bgp.unl", "10.10.5.9"); !ev.Allowed {
		t.Fatalf("expected allowed, got %+v", ev)
	}
	if ev := st.Evaluate(rec, "POST", "/api/v2/sessions/1/nodes/1/cli", "/CI/bgp.unl", "10.10.5.9"); ev.Allowed || ev.Code != "insufficient_scope" {
		t.Fatalf("expected insufficient_scope, got %+v", ev)
	}
	if ev := st.Evaluate(rec, "GET", "/api/v2/labs", "/Prod/core.unl", "10.10.5.9"); ev.Allowed || ev.Code != "lab_not_allowed" {
		t.Fatalf("expected lab_not_allowed, got %+v", ev)
	}
	if ev := st.Evaluate(rec, "GET", "/api/v2/labs", "/CI/bgp.unl", "8.8.8.8"); ev.Allowed || ev.Code != "ip_not_allowed" {
		t.Fatalf("expected ip_not_allowed, got %+v", ev)
	}

	// Token bucket RPM=2.
	if rs := st.AllowRate(rec); !rs.Allowed || rs.Remaining != 1 {
		t.Fatalf("1st rate check unexpected: %+v", rs)
	}
	if rs := st.AllowRate(rec); !rs.Allowed || rs.Remaining != 0 {
		t.Fatalf("2nd rate check unexpected: %+v", rs)
	}
	if rs := st.AllowRate(rec); rs.Allowed || rs.RetrySec < 1 {
		t.Fatalf("3rd rate check should block: %+v", rs)
	}

	// Exchange: downgrade succeeds, escalation fails.
	if _, _, err := st.Exchange(rec, CreateRequest{Scopes: []string{"cli:exec"}, TTLSeconds: 600}); err == nil {
		t.Fatal("expected scope escalation during exchange to fail")
	}
	childPV, childRaw, err := st.Exchange(rec, CreateRequest{
		Scopes:       []string{"labs:read"},
		LabAllowlist: []string{"/CI/bgp.unl"},
		TTLSeconds:   600,
	})
	if err != nil {
		t.Fatalf("Exchange downgrade failed: %v", err)
	}
	if !childPV.Ephemeral {
		t.Fatal("exchanged token should be ephemeral")
	}
	if _, err := st.Verify(childRaw); err != nil {
		t.Fatalf("child Verify failed: %v", err)
	}

	// Rotate + grace overlap.
	newPV, oldPV, newRaw, err := st.Rotate(pv.ID, "alice", false, 24)
	if err != nil {
		t.Fatalf("Rotate: %v", err)
	}
	if oldPV.Status != "grace" || newPV.RotatedFromID != pv.ID {
		t.Fatalf("rotate states wrong: old=%+v new=%+v", oldPV, newPV)
	}
	if _, err := st.Verify(plaintext); err != nil {
		t.Fatalf("old token should work during grace window: %v", err)
	}
	baseTime = baseTime.Add(25 * time.Hour)
	if _, err := st.Verify(plaintext); err == nil {
		t.Fatal("old token should fail after grace_until")
	}
	if _, err := st.Verify(newRaw); err != nil {
		t.Fatalf("new rotated token should remain valid: %v", err)
	}

	// Audit + coalesced Flush/Close persistence + instant revoke.
	st.RecordAudit(newPV.ID, "10.10.5.9", "GET", "/api/v2/labs", "labs:read", 200, 12)
	entries, ok := st.AuditList(newPV.ID, "alice", false, 10)
	if !ok || len(entries) != 1 || entries[0].Status != 200 {
		t.Fatalf("audit list wrong: %+v ok=%v", entries, ok)
	}
	if err := st.Flush(); err != nil {
		t.Fatalf("Flush: %v", err)
	}
	st.Close()
	reloaded, err := NewStore(dir)
	if err != nil {
		t.Fatalf("reload NewStore: %v", err)
	}
	defer reloaded.Close()
	reloaded.SetClock(func() time.Time { return baseTime })
	if _, err := reloaded.Verify(newRaw); err != nil {
		t.Fatalf("reloaded Verify failed: %v", err)
	}
	reloadedEntries, rok := reloaded.AuditList(newPV.ID, "alice", false, 10)
	if !rok || len(reloadedEntries) != 1 || reloadedEntries[0].Status != 200 {
		t.Fatalf("reloaded audit missing after Flush/Close: %+v ok=%v", reloadedEntries, rok)
	}
	if err := reloaded.Revoke(newPV.ID, "alice", false); err != nil {
		t.Fatalf("Revoke: %v", err)
	}
	if _, err := reloaded.Verify(newRaw); err == nil {
		t.Fatal("revoked token must fail immediately")
	}
}

func TestRequiredScopeExactMCPPath(t *testing.T) {
	if got := RequiredScope("POST", "/mcp"); got != "sessions:exec" {
		t.Fatalf("RequiredScope(POST, /mcp) = %q, want sessions:exec", got)
	}
	if got := RequiredScope("POST", "/mcp/"); got != "sessions:exec" {
		t.Fatalf("RequiredScope(POST, /mcp/) = %q, want sessions:exec", got)
	}

	st, err := NewStore(t.TempDir())
	if err != nil {
		t.Fatalf("NewStore: %v", err)
	}
	defer st.Close()
	_, rawExec, err := st.Create("alice", "1", 2, false, CreateRequest{
		Name:        "mcp-exec",
		Scopes:      []string{"sessions:exec"},
		ExpiresDays: 7,
	})
	if err != nil {
		t.Fatalf("Create: %v", err)
	}
	rec, err := st.Verify(rawExec)
	if err != nil {
		t.Fatalf("Verify: %v", err)
	}
	if ev := st.Evaluate(rec, "POST", "/mcp", "", "127.0.0.1"); !ev.Allowed || ev.RequiredScope != "sessions:exec" {
		t.Fatalf("expected sessions:exec PAT allowed on POST /mcp, got %+v", ev)
	}
}
