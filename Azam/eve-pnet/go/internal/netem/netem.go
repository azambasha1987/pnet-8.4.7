package netem

import (
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"strconv"
	"sync"

	"eve-pnet/internal/common"
)

var ifaceRe = regexp.MustCompile(`^[a-zA-Z0-9_.-]{1,15}$`)

// Condition stores non-destructive NetEm impairment settings per (session, link).
// Toggling Enabled=false preserves saved values so users don't lose careful tuning.
type Condition struct {
	Enabled    bool    `json:"enabled"`
	Iface      string  `json:"iface,omitempty"`
	DelayMs    int     `json:"delay_ms"`
	JitterMs   int     `json:"jitter_ms"`
	LossPct    float64 `json:"loss_pct"`
	CorruptPct float64 `json:"corrupt_pct"`
	ReorderPct float64 `json:"reorder_pct"`
	DupPct     float64 `json:"dup_pct"`
	RateKbps   int     `json:"rate_kbps"`
	Applied    bool    `json:"applied,omitempty"`
	ApplyError string  `json:"apply_error,omitempty"`
}

// ValidateIface checks Linux interface name safety (zero shell metacharacters).
func ValidateIface(iface string) error {
	if iface == "" {
		return nil
	}
	if !ifaceRe.MatchString(iface) {
		return fmt.Errorf("invalid interface name %q", iface)
	}
	return nil
}

// BuildTCArgs constructs safe, shell-free arguments for `tc qdisc replace|del dev <iface> root netem ...`.
func BuildTCArgs(iface string, c Condition) []string {
	if !c.Enabled {
		return []string{"qdisc", "del", "dev", iface, "root"}
	}
	args := []string{"qdisc", "replace", "dev", iface, "root", "netem"}
	if c.DelayMs > 0 {
		args = append(args, "delay", strconv.Itoa(c.DelayMs)+"ms")
		if c.JitterMs > 0 {
			args = append(args, strconv.Itoa(c.JitterMs)+"ms")
		}
	}
	if c.LossPct > 0 {
		args = append(args, "loss", strconv.FormatFloat(c.LossPct, 'f', -1, 64)+"%")
	}
	if c.CorruptPct > 0 {
		args = append(args, "corrupt", strconv.FormatFloat(c.CorruptPct, 'f', -1, 64)+"%")
	}
	if c.ReorderPct > 0 {
		if c.DelayMs == 0 {
			args = append(args, "delay", "1ms")
		}
		args = append(args, "reorder", strconv.FormatFloat(c.ReorderPct, 'f', -1, 64)+"%")
	}
	if c.DupPct > 0 {
		args = append(args, "duplicate", strconv.FormatFloat(c.DupPct, 'f', -1, 64)+"%")
	}
	if c.RateKbps > 0 {
		args = append(args, "rate", strconv.Itoa(c.RateKbps)+"kbit")
	}
	return args
}

// Validate checks bounds matching kernel tc-netem constraints.
func (c Condition) Validate() error {
	if err := ValidateIface(c.Iface); err != nil {
		return err
	}
	if c.DelayMs < 0 || c.DelayMs > 60000 || c.JitterMs < 0 || c.JitterMs > 30000 {
		return errors.New("delay/jitter out of range")
	}
	for _, p := range []float64{c.LossPct, c.CorruptPct, c.ReorderPct, c.DupPct} {
		if p < 0 || p > 100 {
			return errors.New("percentage fields must be 0..100")
		}
	}
	if c.RateKbps < 0 || c.RateKbps > 100000000 {
		return errors.New("rate_kbps out of range")
	}
	return nil
}

// Store persists link conditions atomically.
type Store struct {
	mu   sync.RWMutex
	path string
	data map[string]Condition
}

// NewStore creates a NetEm store at dataDir/netem-conditions.json.
func NewStore(dataDir string) *Store {
	if dataDir == "" {
		dataDir = common.DataRoot
	}
	s := &Store{
		path: filepath.Join(dataDir, "netem-conditions.json"),
		data: make(map[string]Condition),
	}
	_ = common.ReadJSONFile(s.path, &s.data)
	return s
}

func (s *Store) Get(sid, lid string) Condition {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.data[sid+":"+lid]
}

// Set replaces the stored condition for (sid, lid) and applies/removes kernel tc-netem when Iface is provided.
// If the previous condition had an active qdisc on a different interface, that qdisc is removed first.
func (s *Store) Set(sid, lid string, c Condition) error {
	if err := c.Validate(); err != nil {
		return err
	}
	s.mu.Lock()
	k := sid + ":" + lid
	prev := s.data[k]
	s.mu.Unlock()
	if prev.Enabled && prev.Iface != "" && prev.Iface != c.Iface {
		_, _ = applyKernelNetEm(Condition{Enabled: false, Iface: prev.Iface})
	}
	c.Applied, c.ApplyError = applyKernelNetEm(c)
	s.mu.Lock()
	defer s.mu.Unlock()
	s.data[k] = c
	return common.AtomicWriteJSON(s.path, s.data, 0o640)
}

// Toggle changes Enabled while keeping all stored impairment parameters intact, and updates kernel tc-netem.
func (s *Store) Toggle(sid, lid string, enabled bool) (Condition, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	k := sid + ":" + lid
	c := s.data[k]
	c.Enabled = enabled
	c.Applied, c.ApplyError = applyKernelNetEm(c)
	s.data[k] = c
	return c, common.AtomicWriteJSON(s.path, s.data, 0o640)
}
