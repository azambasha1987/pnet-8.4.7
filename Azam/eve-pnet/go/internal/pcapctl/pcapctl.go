package pcapctl

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/netem"
)

// BPFTemplates provides built-in quick capture filters matching & exceeding CML 2.11.
var BPFTemplates = map[string]string{
	"all":    "",
	"icmp":   "icmp or icmp6",
	"arp":    "arp",
	"bgp":    "tcp port 179",
	"ospf":   "proto 89",
	"eigrp":  "proto 88",
	"dns":    "port 53",
	"dhcp":   "port 67 or port 68 or port 546 or port 547",
	"stp":    "ether proto 0x88cc or ether host 01:80:c2:00:00:00",
	"lacp":   "ether proto 0x8809",
	"vlan":   "vlan",
	"ssh":    "tcp port 22",
	"http":   "tcp port 80 or tcp port 443",
	"dot11":  "type mgt or type ctl or type data",
	"ip_src": "src host <ip>",
	"ip_dst": "dst host <ip>",
}

// Session represents one containerless packet capture (tcpdump ring file).
type Session struct {
	ID         string             `json:"id"`
	SessionID  string             `json:"session_id"`
	LinkID     string             `json:"link_id"`
	Iface      string             `json:"iface"`
	BPF        string             `json:"bpf"`
	MaxPackets int                `json:"max_packets"`
	MaxTimeS   int                `json:"max_time_s"`
	FilePath   string             `json:"-"`
	FileSize   int64              `json:"file_size"`
	State      string             `json:"state"` // running | stopped | completed | error
	StartedAt  int64              `json:"started_at"`
	StoppedAt  int64              `json:"stopped_at,omitempty"`
	Error      string             `json:"error,omitempty"`
	cancel     context.CancelFunc `json:"-"`
}

// Manager runs sandboxed containerless tcpdump captures with strict limits.
type Manager struct {
	mu       sync.RWMutex
	dir      string
	sessions map[string]*Session
}

// NewManager creates a packet capture controller storing captures under dir.
func NewManager(dir string) *Manager {
	if dir == "" {
		dir = filepath.Join(common.DataRoot, "pcaps")
	}
	_ = os.MkdirAll(dir, 0o750)
	return &Manager{
		dir:      dir,
		sessions: make(map[string]*Session),
	}
}

// ValidateBPF rejects shell metacharacters, leading option flags, or oversized expressions.
func ValidateBPF(expr string) error {
	if len(expr) > 256 {
		return errors.New("BPF expression exceeds 256 characters")
	}
	if strings.HasPrefix(strings.TrimSpace(expr), "-") {
		return errors.New("BPF expression cannot start with '-'")
	}
	if strings.ContainsAny(expr, ";|&`$\\\n\r\x00") {
		return errors.New("BPF expression contains disallowed characters")
	}
	return nil
}

func validCaptureLinkID(lid string) bool {
	if common.ValidNodeID(lid) || lid == "wifi" {
		return true
	}
	if strings.HasPrefix(lid, "vunl") && netem.ValidateIface(lid) == nil {
		return true
	}
	return false
}

// Start launches a bounded tcpdump capture on iface (or returns a stubbed record if dry).
func (m *Manager) Start(sid, lid, iface, bpf string, maxPackets, maxTimeS int) (*Session, error) {
	if !common.ValidNodeID(sid) {
		return nil, errors.New("invalid session_id")
	}
	if !validCaptureLinkID(lid) {
		return nil, errors.New("invalid link_id")
	}
	iface = strings.TrimSpace(iface)
	if iface == "" {
		return nil, errors.New("interface name is required")
	}
	if err := netem.ValidateIface(iface); err != nil {
		return nil, err
	}
	if err := ValidateBPF(bpf); err != nil {
		return nil, err
	}
	if maxPackets <= 0 {
		maxPackets = 500
	}
	if maxPackets > 100000 {
		maxPackets = 100000
	}
	if maxTimeS <= 0 {
		maxTimeS = 300
	}
	if maxTimeS > 3600 {
		maxTimeS = 3600
	}
	key := sid + ":" + lid
	m.Stop(sid, lid)

	id := "cap_" + common.RandomHex(6)
	fp, err := common.SafeJoin(m.dir, fmt.Sprintf("%s_%s.pcap", sid, lid))
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(maxTimeS)*time.Second)
	s := &Session{
		ID:         id,
		SessionID:  sid,
		LinkID:     lid,
		Iface:      iface,
		BPF:        strings.TrimSpace(bpf),
		MaxPackets: maxPackets,
		MaxTimeS:   maxTimeS,
		FilePath:   fp,
		State:      "running",
		StartedAt:  time.Now().Unix(),
		cancel:     cancel,
	}
	m.mu.Lock()
	m.sessions[key] = s
	m.mu.Unlock()

	args := []string{"-i", iface, "-n", "-U", "-s", "0", "-c", fmt.Sprintf("%d", maxPackets), "-w", fp}
	if s.BPF != "" {
		args = append(args, s.BPF)
	}
	go func() {
		defer cancel()
		cmd := exec.CommandContext(ctx, "tcpdump", args...)
		err := cmd.Run()
		m.mu.Lock()
		defer m.mu.Unlock()
		if cur := m.sessions[key]; cur != s {
			return
		}
		s.StoppedAt = time.Now().Unix()
		if st, serr := os.Stat(fp); serr == nil {
			s.FileSize = st.Size()
		}
		if err != nil && !errors.Is(ctx.Err(), context.Canceled) && !errors.Is(ctx.Err(), context.DeadlineExceeded) {
			s.State = "error"
			s.Error = err.Error()
		} else if errors.Is(ctx.Err(), context.Canceled) {
			s.State = "stopped"
		} else {
			s.State = "completed"
		}
	}()
	return m.clone(s), nil
}

// Stop terminates an active capture cleanly.
func (m *Manager) Stop(sid, lid string) (*Session, bool) {
	key := sid + ":" + lid
	m.mu.Lock()
	s, ok := m.sessions[key]
	if !ok {
		m.mu.Unlock()
		return nil, false
	}
	if s.cancel != nil {
		s.cancel()
	}
	if s.State == "running" {
		s.State = "stopped"
		s.StoppedAt = time.Now().Unix()
	}
	cp := m.clone(s)
	m.mu.Unlock()
	return cp, true
}

// StopAll terminates all active captures cleanly (e.g. on service shutdown).
func (m *Manager) StopAll() {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := time.Now().Unix()
	for _, s := range m.sessions {
		if s.cancel != nil {
			s.cancel()
		}
		if s.State == "running" {
			s.State = "stopped"
			s.StoppedAt = now
		}
	}
}

// Status returns metadata for a capture session.
func (m *Manager) Status(sid, lid string) (*Session, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	s, ok := m.sessions[sid+":"+lid]
	if !ok {
		return nil, false
	}
	cp := m.clone(s)
	if st, err := os.Stat(s.FilePath); err == nil {
		cp.FileSize = st.Size()
	}
	return cp, true
}

// ListAll returns all known capture sessions (wired + wireless integration).
func (m *Manager) ListAll() []Session {
	m.mu.RLock()
	defer m.mu.RUnlock()
	out := make([]Session, 0, len(m.sessions))
	for _, s := range m.sessions {
		out = append(out, *m.clone(s))
	}
	return out
}

func (m *Manager) clone(s *Session) *Session {
	cp := *s
	cp.cancel = nil
	return &cp
}
