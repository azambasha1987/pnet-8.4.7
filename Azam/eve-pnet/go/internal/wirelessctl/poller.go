package wirelessctl

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

var validWifiIfaceRe = regexp.MustCompile(`^wlan[0-9](_[0-9]+)?$`)

// TruthTarget configures one background guest-truth poll target.
type TruthTarget struct {
	SessionID  string `json:"session_id"`
	NodeID     string `json:"node_id"`
	Role       string `json:"role"`                 // sta | ap
	Ifc        string `json:"ifc"`                  // wlan0
	Target     string `json:"target"`               // console.sock path or host:port
	IntervalS  int    `json:"interval_s"`           // 5..300 (default 30)
	Enabled    bool   `json:"enabled"`
	LastPollTs int64  `json:"last_poll_ts,omitempty"`
	LastError  string `json:"last_error,omitempty"`
	PollCount  int64  `json:"poll_count,omitempty"`
}

// Validate normalizes defaults and checks allow-listed fields for TruthTarget.
func (t *TruthTarget) Validate() error {
	t.SessionID = strings.TrimSpace(t.SessionID)
	t.NodeID = strings.TrimSpace(t.NodeID)
	if t.SessionID == "" || t.NodeID == "" {
		return errors.New("session_id and node_id are required")
	}
	t.Role = strings.ToLower(strings.TrimSpace(t.Role))
	if t.Role == "" {
		t.Role = "sta"
	}
	if t.Role != "sta" && t.Role != "ap" {
		return errors.New("role must be sta or ap")
	}
	t.Ifc = strings.TrimSpace(t.Ifc)
	if t.Ifc == "" {
		t.Ifc = "wlan0"
	}
	if !validWifiIfaceRe.MatchString(t.Ifc) {
		return errors.New("invalid wireless interface name")
	}
	t.Target = strings.TrimSpace(t.Target)
	if t.Target == "" {
		t.Target = fmt.Sprintf("/opt/unetlab/tmp/%s/%s/console.sock", t.SessionID, t.NodeID)
	}
	if !strings.HasPrefix(t.Target, "/") {
		if _, _, err := net.SplitHostPort(t.Target); err != nil {
			return errors.New("invalid target; use socket path or host:port")
		}
	}
	if t.IntervalS == 0 {
		t.IntervalS = 30
	}
	if t.IntervalS < 5 || t.IntervalS > 300 {
		return errors.New("interval_s must be between 5 and 300")
	}
	return nil
}

// PollFunc executes a single truth probe against a node without stomping an open console.
type PollFunc func(ctx context.Context, t TruthTarget) TruthSnapshot

// DefaultTruthPollFunc invokes /opt/unetlab/scripts/pnet-wifi-truth.py with allow-listed args.
func DefaultTruthPollFunc(ctx context.Context, t TruthTarget) TruthSnapshot {
	snap := TruthSnapshot{NodeID: t.NodeID, Role: t.Role, CheckedAtTs: time.Now().Unix()}
	args := []string{"/opt/unetlab/scripts/pnet-wifi-truth.py", "--role", t.Role, "--ifc", t.Ifc}
	if strings.HasPrefix(t.Target, "/") {
		args = append(args, "--sock", t.Target)
	} else if h, pStr, err := net.SplitHostPort(t.Target); err == nil {
		args = append(args, "--host", h, "--port", pStr)
	} else {
		snap.Error = "invalid target"
		return snap
	}
	pctx, cancel := context.WithTimeout(ctx, 18*time.Second)
	defer cancel()
	out, perr := exec.CommandContext(pctx, "python3", args...).Output()
	var parsed struct {
		WPAState   string `json:"wpa_state"`
		SSID       string `json:"ssid"`
		BSSID      string `json:"bssid"`
		RSSI       *int   `json:"rssi"`
		Associated bool   `json:"associated"`
		AssocCount int    `json:"assoc_count"`
		Error      string `json:"error"`
	}
	if len(out) > 0 {
		_ = json.Unmarshal(out, &parsed)
	}
	if perr != nil && parsed.Error == "" {
		parsed.Error = perr.Error()
	}
	snap.WPAState = parsed.WPAState
	snap.SSID = parsed.SSID
	snap.BSSID = parsed.BSSID
	snap.RSSI = parsed.RSSI
	snap.Error = parsed.Error
	snap.Busy = strings.Contains(strings.ToLower(parsed.Error), "busy")
	if t.Role == "ap" {
		snap.Authorized = parsed.AssocCount > 0 && parsed.Error == ""
	} else {
		snap.Authorized = parsed.Associated && parsed.Error == ""
	}
	return snap
}

// TruthPoller periodically polls registered wireless nodes into Store.SetTruth
// while staying completely idle when no targets are enabled.
type TruthPoller struct {
	mu        sync.RWMutex
	store     *Store
	pollFn    PollFunc
	path      string
	targets   map[string]*TruthTarget // key: sid + ":" + nid
	stopCh    chan struct{}
	doneCh    chan struct{}
	started   bool
	tickEvery time.Duration
}

// NewTruthPoller constructs a persisted background poller rooted at dataDir/wireless/truth-targets.json.
func NewTruthPoller(store *Store, dataDir string, pollFn PollFunc) *TruthPoller {
	if dataDir == "" {
		dataDir = common.DataRoot
	}
	if pollFn == nil {
		pollFn = DefaultTruthPollFunc
	}
	wdir := filepath.Join(dataDir, "wireless")
	_ = os.MkdirAll(wdir, 0o750)
	tp := &TruthPoller{
		store:     store,
		pollFn:    pollFn,
		path:      filepath.Join(wdir, "truth-targets.json"),
		targets:   make(map[string]*TruthTarget),
		tickEvery: time.Second,
	}
	tp.loadLocked()
	return tp
}

func targetKey(sid, nid string) string { return sid + ":" + nid }

func (tp *TruthPoller) loadLocked() {
	var list []*TruthTarget
	if err := common.ReadJSONFile(tp.path, &list); err != nil {
		return
	}
	for _, t := range list {
		if t == nil {
			continue
		}
		if err := t.Validate(); err != nil {
			continue
		}
		tp.targets[targetKey(t.SessionID, t.NodeID)] = t
	}
}

func (tp *TruthPoller) save() {
	tp.mu.RLock()
	list := make([]*TruthTarget, 0, len(tp.targets))
	for _, t := range tp.targets {
		cp := *t
		list = append(list, &cp)
	}
	tp.mu.RUnlock()
	sort.Slice(list, func(i, j int) bool {
		if list[i].SessionID != list[j].SessionID {
			return list[i].SessionID < list[j].SessionID
		}
		return list[i].NodeID < list[j].NodeID
	})
	_ = common.AtomicWriteJSON(tp.path, list, 0o640)
}

// SetTarget upserts or removes (when enabled=false) a watch target.
func (tp *TruthPoller) SetTarget(t TruthTarget) (TruthTarget, error) {
	if !t.Enabled {
		tp.RemoveTarget(t.SessionID, t.NodeID)
		return t, nil
	}
	if err := t.Validate(); err != nil {
		return TruthTarget{}, err
	}
	k := targetKey(t.SessionID, t.NodeID)
	tp.mu.Lock()
	if prev, ok := tp.targets[k]; ok {
		t.LastPollTs = prev.LastPollTs
		t.LastError = prev.LastError
		t.PollCount = prev.PollCount
	}
	cp := t
	tp.targets[k] = &cp
	tp.mu.Unlock()
	tp.save()
	return cp, nil
}

// RemoveTarget stops watching (sid, nid) and updates disk state.
func (tp *TruthPoller) RemoveTarget(sid, nid string) {
	k := targetKey(strings.TrimSpace(sid), strings.TrimSpace(nid))
	tp.mu.Lock()
	_, existed := tp.targets[k]
	delete(tp.targets, k)
	tp.mu.Unlock()
	if existed {
		tp.save()
	}
}

// ListTargets returns all watch targets for session sid (or all sessions if sid == "").
func (tp *TruthPoller) ListTargets(sid string) []TruthTarget {
	tp.mu.RLock()
	defer tp.mu.RUnlock()
	out := []TruthTarget{}
	for _, t := range tp.targets {
		if sid == "" || t.SessionID == sid {
			out = append(out, *t)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].SessionID != out[j].SessionID {
			return out[i].SessionID < out[j].SessionID
		}
		return out[i].NodeID < out[j].NodeID
	})
	return out
}

// Start launches the single background polling loop idempotently.
func (tp *TruthPoller) Start() {
	tp.mu.Lock()
	if tp.started {
		tp.mu.Unlock()
		return
	}
	tp.started = true
	tp.stopCh = make(chan struct{})
	tp.doneCh = make(chan struct{})
	stopCh, doneCh, tickEvery := tp.stopCh, tp.doneCh, tp.tickEvery
	tp.mu.Unlock()

	go func() {
		defer close(doneCh)
		ticker := time.NewTicker(tickEvery)
		defer ticker.Stop()
		for {
			select {
			case <-stopCh:
				return
			case now := <-ticker.C:
				tp.pollDue(stopCh, now)
			}
		}
	}()
}

// Stop terminates the background polling loop cleanly.
func (tp *TruthPoller) Stop() {
	tp.mu.Lock()
	if !tp.started {
		tp.mu.Unlock()
		return
	}
	tp.started = false
	stopCh, doneCh := tp.stopCh, tp.doneCh
	tp.mu.Unlock()
	close(stopCh)
	<-doneCh
}

func (tp *TruthPoller) pollDue(stopCh <-chan struct{}, now time.Time) {
	nowUnix := now.Unix()
	tp.mu.RLock()
	var due []TruthTarget
	for _, t := range tp.targets {
		if t.Enabled && (t.LastPollTs == 0 || nowUnix-t.LastPollTs >= int64(t.IntervalS)) {
			due = append(due, *t)
		}
	}
	tp.mu.RUnlock()
	if len(due) == 0 {
		return
	}
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		select {
		case <-stopCh:
			cancel()
		case <-ctx.Done():
		}
	}()
	defer cancel()

	for _, t := range due {
		select {
		case <-stopCh:
			return
		default:
		}
		snap := tp.pollFn(ctx, t)
		// Never stomp an open console's last verified truth with a busy transient error.
		if !snap.Busy && tp.store != nil {
			tp.store.SetTruth(t.SessionID, snap)
		}
		tp.mu.Lock()
		if cur, ok := tp.targets[targetKey(t.SessionID, t.NodeID)]; ok {
			cur.LastPollTs = time.Now().Unix()
			cur.LastError = snap.Error
			cur.PollCount++
		}
		tp.mu.Unlock()
	}
}
