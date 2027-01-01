package uiprefs

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"testing"
)

func TestUserPrefsStoreMergeAndReload(t *testing.T) {
	p := filepath.Join(t.TempDir(), "ui-prefs.json")
	s := NewUserPrefsStore(p)

	_, err := s.Merge("admin", map[string]json.RawMessage{
		"split_mode":   json.RawMessage(`"2x2"`),
		"split_ratios": json.RawMessage(`{"1p2":{"col":95,"row":10}}`),
		"theme_mode":   json.RawMessage(`"solarized-light"`),
		"hud_enabled":  json.RawMessage(`false`),
		"hud_delay":    json.RawMessage(`200`),
		"nw_docked":    json.RawMessage(`true`),
		"nw_unit":      json.RawMessage(`"kbps"`),
		"nw_idle_min":  json.RawMessage(`15`),
		"nw_profiles":  json.RawMessage(`{"Debug-Set-1":[{"proto":"bgp"}]}`),
	})
	if err != nil {
		t.Fatalf("Merge failed: %v", err)
	}

	// Reload from disk to verify persistence across restarts
	s2 := NewUserPrefsStore(p)
	got := s2.Get("admin")
	if got.SplitMode != "2x2" || got.ThemeMode != "solarized-light" {
		t.Fatalf("unexpected mode/theme: %+v", got)
	}
	if got.SplitRatios["1p2"].Col != 80 || got.SplitRatios["1p2"].Row != 20 {
		t.Fatalf("expected ratios clamped to 20..80, got %+v", got.SplitRatios["1p2"])
	}
	if got.HUDEnabled == nil || *got.HUDEnabled != false || got.HUDDelay == nil || *got.HUDDelay != 200 {
		t.Fatalf("unexpected hud prefs: %+v", got)
	}
	if got.NWDocked == nil || !*got.NWDocked || got.NWUnit != "kbps" || got.NWIdleMin == nil || *got.NWIdleMin != 15 {
		t.Fatalf("unexpected nw prefs: %+v", got)
	}
	if len(got.NWProfiles["Debug-Set-1"]) != 1 {
		t.Fatalf("unexpected nw_profiles: %+v", got.NWProfiles)
	}
	// Per-user isolation
	if s2.Get("bob").SplitMode != "" {
		t.Fatal("expected bob prefs empty")
	}
	// Reject unknown keys and bad values
	if _, err := s2.Merge("admin", map[string]json.RawMessage{"evil": json.RawMessage(`1`)}); err == nil {
		t.Fatal("expected unknown key rejected")
	}
	if _, err := s2.Merge("admin", map[string]json.RawMessage{"hud_delay": json.RawMessage(`999`)}); err == nil {
		t.Fatal("expected bad hud_delay rejected")
	}
}

func TestLabUIStoreScopesAndValidation(t *testing.T) {
	dir := t.TempDir()
	s := NewLabUIStore(dir)
	labID := "11111111-2222-3333-4444-555555555555"

	if _, err := s.SetScope("../escape", "link_pins", json.RawMessage(`[]`), "admin"); err == nil {
		t.Fatal("expected traversal lab uuid rejected")
	}
	if _, err := s.SetScope(labID, "link_pins", json.RawMessage(`[{"edgeId":"net1","x":-5,"y":240}]`), "admin"); err != nil {
		t.Fatalf("SetScope link_pins failed: %v", err)
	}
	if _, err := s.SetScope(labID, "rack_map", json.RawMessage(`{"1":{"rack":0,"u":1}}`), "admin"); err != nil {
		t.Fatalf("SetScope rack_map failed: %v", err)
	}
	if _, err := s.SetScope(labID, "rack_extra", json.RawMessage(`[{"name":"UPS1"}]`), "admin"); err != nil {
		t.Fatalf("SetScope rack_extra failed: %v", err)
	}
	if _, err := s.SetScope(labID, "unknown", json.RawMessage(`{}`), "admin"); err == nil {
		t.Fatal("expected unknown scope rejected")
	}

	got, err := NewLabUIStore(dir).Get(labID)
	if err != nil {
		t.Fatalf("Get failed: %v", err)
	}
	if len(got.LinkPins) != 1 || got.LinkPins[0].EdgeID != "net1" || got.LinkPins[0].X != 0 || got.LinkPins[0].Y != 240 {
		t.Fatalf("unexpected link_pins: %+v", got.LinkPins)
	}
	if _, ok := got.RackMap["1"]; !ok || got.RackExtra == nil {
		t.Fatalf("unexpected rack state: %+v", got)
	}

	// Clearing link_pins must serialize as "link_pins":[] (never omitted) so other browsers clear stale cache.
	clearedDoc, err := s.SetScope(labID, "link_pins", json.RawMessage(`[]`), "admin")
	if err != nil {
		t.Fatalf("clear link_pins failed: %v", err)
	}
	rawCleared, err := json.Marshal(clearedDoc)
	if err != nil {
		t.Fatalf("marshal cleared doc failed: %v", err)
	}
	if !bytes.Contains(rawCleared, []byte(`"link_pins":[]`)) {
		t.Fatalf("expected explicit empty link_pins array in JSON, got %s", string(rawCleared))
	}
	reloadedCleared, err := NewLabUIStore(dir).Get(labID)
	if err != nil {
		t.Fatalf("Get cleared failed: %v", err)
	}
	if reloadedCleared.LinkPins == nil || len(reloadedCleared.LinkPins) != 0 {
		t.Fatalf("expected non-nil empty LinkPins after reload, got %#v", reloadedCleared.LinkPins)
	}

	// Untouched lab must serialize link_pins as null (distinguishable from explicitly cleared []).
	freshDoc, err := NewLabUIStore(dir).Get("99999999-8888-7777-6666-555555555555")
	if err != nil {
		t.Fatalf("Get fresh failed: %v", err)
	}
	rawFresh, err := json.Marshal(freshDoc)
	if err != nil {
		t.Fatalf("marshal fresh doc failed: %v", err)
	}
	if !bytes.Contains(rawFresh, []byte(`"link_pins":null`)) {
		t.Fatalf("expected null link_pins for untouched lab, got %s", string(rawFresh))
	}
}
