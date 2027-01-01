package uiprefs

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

const (
	MaxUserPrefsBytes = 32 << 10 // 32 KiB per user
	MaxLabUIBytes     = 64 << 10 // 64 KiB per lab
	MaxUsers          = 256
	MaxNWProfiles     = 20
	MaxNWProfileItems = 6
	MaxLinkPins       = 50
	MaxRackMapKeys    = 512
	MaxRackExtraItems = 128
)

var (
	validSplitModes = map[string]bool{
		"single": true, "1x2": true, "2x1": true, "1p2": true, "2x2": true,
	}
	validThemeModes = map[string]bool{
		"auto": true, "dark": true, "light": true, "solarized-light": true,
	}
	validHUDDelays = map[int]bool{
		0: true, 80: true, 200: true,
	}
	validNWUnits = map[string]bool{
		"pps": true, "kbps": true,
	}
	validNWIdle = map[int]bool{
		0: true, 5: true, 15: true,
	}
)

// RatioPair holds clamped horizontal/vertical split percentages for a layout mode.
type RatioPair struct {
	Col int `json:"col"`
	Row int `json:"row"`
}

// UserPrefs stores per-username UI preferences persisted across browsers & Private Browsing.
type UserPrefs struct {
	SplitMode   string               `json:"split_mode,omitempty"`
	SplitRatios map[string]RatioPair `json:"split_ratios,omitempty"`
	ThemeMode   string               `json:"theme_mode,omitempty"`
	HUDEnabled  *bool                `json:"hud_enabled,omitempty"`
	HUDDelay    *int                 `json:"hud_delay,omitempty"`
	NWDocked    *bool                `json:"nw_docked,omitempty"`
	NWUnit      string               `json:"nw_unit,omitempty"`
	NWIdleMin   *int                 `json:"nw_idle_min,omitempty"`
	NWProfiles  map[string][]any     `json:"nw_profiles,omitempty"`
	UpdatedAt   string               `json:"updated_at,omitempty"`
}

// UserPrefsStore persists per-username UserPrefs in a single bounded JSON file.
type UserPrefsStore struct {
	mu    sync.RWMutex
	path  string
	Users map[string]UserPrefs `json:"users"`
}

func NewUserPrefsStore(path string) *UserPrefsStore {
	if strings.TrimSpace(path) == "" {
		path = filepath.Join(common.DataRoot, "ui-prefs.json")
	}
	s := &UserPrefsStore{
		path:  path,
		Users: make(map[string]UserPrefs),
	}
	s.load()
	return s
}

func (s *UserPrefsStore) load() {
	b, err := os.ReadFile(s.path)
	if err != nil {
		return
	}
	var doc struct {
		Users map[string]UserPrefs `json:"users"`
	}
	if err := json.Unmarshal(b, &doc); err == nil && doc.Users != nil {
		s.Users = doc.Users
	}
}

func clampPct(v int) int {
	if v < 20 {
		return 20
	}
	if v > 80 {
		return 80
	}
	return v
}

func cloneUserPrefs(in UserPrefs) UserPrefs {
	out := in
	if in.SplitRatios != nil {
		out.SplitRatios = make(map[string]RatioPair, len(in.SplitRatios))
		for k, v := range in.SplitRatios {
			out.SplitRatios[k] = v
		}
	}
	if in.HUDEnabled != nil {
		b := *in.HUDEnabled
		out.HUDEnabled = &b
	}
	if in.HUDDelay != nil {
		n := *in.HUDDelay
		out.HUDDelay = &n
	}
	if in.NWDocked != nil {
		b := *in.NWDocked
		out.NWDocked = &b
	}
	if in.NWIdleMin != nil {
		n := *in.NWIdleMin
		out.NWIdleMin = &n
	}
	if in.NWProfiles != nil {
		out.NWProfiles = make(map[string][]any, len(in.NWProfiles))
		for k, v := range in.NWProfiles {
			cp := make([]any, len(v))
			copy(cp, v)
			out.NWProfiles[k] = cp
		}
	}
	return out
}

// Get returns a copy of stored preferences for username (empty struct if unset).
func (s *UserPrefsStore) Get(username string) UserPrefs {
	key := strings.TrimSpace(username)
	s.mu.RLock()
	defer s.mu.RUnlock()
	if cur, ok := s.Users[key]; ok {
		return cloneUserPrefs(cur)
	}
	return UserPrefs{}
}

// Merge validates and merges only allowlisted keys from patch into username's stored prefs.
func (s *UserPrefsStore) Merge(username string, patch map[string]json.RawMessage) (UserPrefs, error) {
	key := strings.TrimSpace(username)
	if key == "" || len(key) > 64 {
		return UserPrefs{}, errors.New("invalid username")
	}
	s.mu.Lock()
	defer s.mu.Unlock()

	if _, exists := s.Users[key]; !exists && len(s.Users) >= MaxUsers {
		return UserPrefs{}, errors.New("user preference store limit reached")
	}
	cur := cloneUserPrefs(s.Users[key])

	for k, raw := range patch {
		switch k {
		case "split_mode":
			var v string
			if err := json.Unmarshal(raw, &v); err != nil {
				return UserPrefs{}, errors.New("invalid split_mode")
			}
			v = strings.TrimSpace(v)
			if v != "" && !validSplitModes[v] {
				return UserPrefs{}, fmt.Errorf("unsupported split_mode: %s", v)
			}
			cur.SplitMode = v
		case "split_ratios":
			var m map[string]RatioPair
			if err := json.Unmarshal(raw, &m); err != nil {
				return UserPrefs{}, errors.New("invalid split_ratios")
			}
			clean := make(map[string]RatioPair, len(m))
			for mk, pair := range m {
				if validSplitModes[mk] && mk != "single" {
					clean[mk] = RatioPair{Col: clampPct(pair.Col), Row: clampPct(pair.Row)}
				}
			}
			cur.SplitRatios = clean
		case "theme_mode":
			var v string
			if err := json.Unmarshal(raw, &v); err != nil {
				return UserPrefs{}, errors.New("invalid theme_mode")
			}
			v = strings.ToLower(strings.TrimSpace(v))
			if v != "" && !validThemeModes[v] {
				return UserPrefs{}, fmt.Errorf("unsupported theme_mode: %s", v)
			}
			cur.ThemeMode = v
		case "hud_enabled":
			var v bool
			if err := json.Unmarshal(raw, &v); err != nil {
				return UserPrefs{}, errors.New("invalid hud_enabled")
			}
			cur.HUDEnabled = &v
		case "hud_delay":
			var v int
			if err := json.Unmarshal(raw, &v); err != nil || !validHUDDelays[v] {
				return UserPrefs{}, errors.New("invalid hud_delay (allowed: 0, 80, 200)")
			}
			cur.HUDDelay = &v
		case "nw_docked":
			var v bool
			if err := json.Unmarshal(raw, &v); err != nil {
				return UserPrefs{}, errors.New("invalid nw_docked")
			}
			cur.NWDocked = &v
		case "nw_unit":
			var v string
			if err := json.Unmarshal(raw, &v); err != nil {
				return UserPrefs{}, errors.New("invalid nw_unit")
			}
			v = strings.ToLower(strings.TrimSpace(v))
			if v != "" && !validNWUnits[v] {
				return UserPrefs{}, fmt.Errorf("unsupported nw_unit: %s", v)
			}
			cur.NWUnit = v
		case "nw_idle_min":
			var v int
			if err := json.Unmarshal(raw, &v); err != nil || !validNWIdle[v] {
				return UserPrefs{}, errors.New("invalid nw_idle_min (allowed: 0, 5, 15)")
			}
			cur.NWIdleMin = &v
		case "nw_profiles":
			var m map[string][]any
			if err := json.Unmarshal(raw, &m); err != nil {
				return UserPrefs{}, errors.New("invalid nw_profiles")
			}
			if len(m) > MaxNWProfiles {
				return UserPrefs{}, fmt.Errorf("too many nw_profiles (max %d)", MaxNWProfiles)
			}
			clean := make(map[string][]any, len(m))
			for name, items := range m {
				name = strings.TrimSpace(name)
				if name == "" || len(name) > 48 {
					return UserPrefs{}, errors.New("invalid nw_profiles name")
				}
				if len(items) > MaxNWProfileItems {
					return UserPrefs{}, fmt.Errorf("profile %q exceeds %d items", name, MaxNWProfileItems)
				}
				clean[name] = items
			}
			cur.NWProfiles = clean
		default:
			return UserPrefs{}, fmt.Errorf("unsupported preference key: %s", k)
		}
	}

	cur.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
	if enc, err := json.Marshal(cur); err != nil || len(enc) > MaxUserPrefsBytes {
		return UserPrefs{}, errors.New("user preferences exceed 32 KiB limit")
	}

	usersClone := make(map[string]UserPrefs, len(s.Users)+1)
	for uk, uv := range s.Users {
		usersClone[uk] = uv
	}
	usersClone[key] = cur
	if err := common.AtomicWriteJSON(s.path, map[string]any{"users": usersClone}, 0o640); err != nil {
		return UserPrefs{}, err
	}
	s.Users = usersClone
	return cloneUserPrefs(cur), nil
}

// LinkPin represents a persisted Link Hover HUD pinned card for a lab.
type LinkPin struct {
	EdgeID string `json:"edgeId"`
	X      int    `json:"x"`
	Y      int    `json:"y"`
}

// LabUIDoc stores shared per-lab UI state (Link Hover pins + Rack View layout/extras).
type LabUIDoc struct {
	LabID     string         `json:"lab_id"`
	LinkPins  []LinkPin      `json:"link_pins"`
	RackMap   map[string]any `json:"rack_map,omitempty"`
	RackExtra any            `json:"rack_extra,omitempty"`
	UpdatedBy string         `json:"updated_by,omitempty"`
	UpdatedAt string         `json:"updated_at,omitempty"`
}

// LabUIStore stores per-lab LabUIDoc files in <baseDir>/<lab_uuid>.json.
type LabUIStore struct {
	mu      sync.Mutex
	baseDir string
}

func NewLabUIStore(baseDir string) *LabUIStore {
	if strings.TrimSpace(baseDir) == "" {
		baseDir = filepath.Join(common.DataRoot, "lab-ui")
	}
	return &LabUIStore{baseDir: baseDir}
}

func (s *LabUIStore) labPath(labID string) (string, error) {
	id := strings.ToLower(strings.TrimSpace(labID))
	if !common.ValidUUID(id) {
		return "", errors.New("invalid lab uuid")
	}
	return common.SafeJoin(s.baseDir, id+".json")
}

func (s *LabUIStore) readUnlocked(labID string) (LabUIDoc, error) {
	p, err := s.labPath(labID)
	if err != nil {
		return LabUIDoc{}, err
	}
	doc := LabUIDoc{LabID: strings.ToLower(strings.TrimSpace(labID))}
	b, err := os.ReadFile(p)
	if err != nil {
		if os.IsNotExist(err) {
			return doc, nil
		}
		return LabUIDoc{}, err
	}
	_ = json.Unmarshal(b, &doc)
	doc.LabID = strings.ToLower(strings.TrimSpace(labID))
	return doc, nil
}

// Get returns the full shared UI state for labID.
func (s *LabUIStore) Get(labID string) (LabUIDoc, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.readUnlocked(labID)
}

// SetScope updates one validated scope ("link_pins", "rack_map", or "rack_extra") for labID.
func (s *LabUIStore) SetScope(labID, scope string, raw json.RawMessage, actor string) (LabUIDoc, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	p, err := s.labPath(labID)
	if err != nil {
		return LabUIDoc{}, err
	}
	doc, err := s.readUnlocked(labID)
	if err != nil {
		return LabUIDoc{}, err
	}

	switch scope {
	case "link_pins":
		var pins []LinkPin
		if err := json.Unmarshal(raw, &pins); err != nil {
			return LabUIDoc{}, errors.New("invalid link_pins array")
		}
		if len(pins) > MaxLinkPins {
			return LabUIDoc{}, fmt.Errorf("too many link_pins (max %d)", MaxLinkPins)
		}
		clean := make([]LinkPin, 0, len(pins))
		for _, pin := range pins {
			eid := strings.TrimSpace(pin.EdgeID)
			if eid == "" || len(eid) > 96 {
				continue
			}
			x := pin.X
			y := pin.Y
			if x < 0 {
				x = 0
			} else if x > 16000 {
				x = 16000
			}
			if y < 0 {
				y = 0
			} else if y > 16000 {
				y = 16000
			}
			clean = append(clean, LinkPin{EdgeID: eid, X: x, Y: y})
		}
		doc.LinkPins = clean
	case "rack_map":
		var m map[string]any
		if string(raw) == "null" {
			m = nil
		} else if err := json.Unmarshal(raw, &m); err != nil {
			return LabUIDoc{}, errors.New("invalid rack_map object")
		}
		if len(m) > MaxRackMapKeys {
			return LabUIDoc{}, fmt.Errorf("rack_map exceeds %d keys", MaxRackMapKeys)
		}
		doc.RackMap = m
	case "rack_extra":
		var val any
		if err := json.Unmarshal(raw, &val); err != nil {
			return LabUIDoc{}, errors.New("invalid rack_extra value")
		}
		switch v := val.(type) {
		case nil:
			doc.RackExtra = nil
		case []any:
			if len(v) > MaxRackExtraItems {
				return LabUIDoc{}, fmt.Errorf("rack_extra exceeds %d items", MaxRackExtraItems)
			}
			doc.RackExtra = v
		case map[string]any:
			if len(v) > MaxRackExtraItems {
				return LabUIDoc{}, fmt.Errorf("rack_extra exceeds %d keys", MaxRackExtraItems)
			}
			doc.RackExtra = v
		default:
			return LabUIDoc{}, errors.New("rack_extra must be array, object, or null")
		}
	default:
		return LabUIDoc{}, errors.New("unsupported lab-ui scope (allowed: link_pins, rack_map, rack_extra)")
	}

	doc.UpdatedBy = actor
	doc.UpdatedAt = time.Now().UTC().Format(time.RFC3339)
	enc, err := json.Marshal(doc)
	if err != nil || len(enc) > MaxLabUIBytes {
		return LabUIDoc{}, errors.New("lab-ui payload exceeds 64 KiB limit")
	}
	if err := common.AtomicWriteJSON(p, doc, 0o640); err != nil {
		return LabUIDoc{}, err
	}
	return doc, nil
}
