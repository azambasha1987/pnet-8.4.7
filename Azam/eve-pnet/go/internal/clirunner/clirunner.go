package clirunner

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/consolemux"
)

// DriverProfile defines prompt/paging/config behavior for one NOS family.
type DriverProfile struct {
	Name          string
	DisablePager  string
	EnableCmd     string
	ConfigEnter   string
	ConfigExit    string
	DoPrefix      bool
	PromptPattern string
}

// Drivers covers 14+ multi-vendor network OSes out of the box (far beyond CML's Cisco-centric Unicon).
var Drivers = map[string]DriverProfile{
	"ios":      {Name: "ios", DisablePager: "terminal length 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: true, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
	"iosxe":    {Name: "iosxe", DisablePager: "terminal length 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: true, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
	"nxos":     {Name: "nxos", DisablePager: "terminal length 0", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: false, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
	"iosxr":    {Name: "iosxr", DisablePager: "terminal length 0", ConfigEnter: "configure terminal", ConfigExit: "commit\nend", DoPrefix: true, PromptPattern: `(?m)[\w./:\-]+(\([\w\-]+\))?#\s*$`},
	"eos":      {Name: "eos", DisablePager: "terminal length 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: false, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
	"junos":    {Name: "junos", DisablePager: "set cli screen-length 0", ConfigEnter: "configure", ConfigExit: "commit and-quit", DoPrefix: false, PromptPattern: `(?m)[\w.\-@]+[>#]\s*$`},
	"srl":      {Name: "srl", DisablePager: "environment complete-on-space false", ConfigEnter: "enter candidate", ConfigExit: "commit stay\nquit", DoPrefix: false, PromptPattern: `(?m)(?:--\{.*\}--\[.*\]--|[\w.\-]+#)\s*$`},
	"asa":      {Name: "asa", DisablePager: "terminal pager 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: false, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
	"ftd":      {Name: "ftd", DisablePager: "terminal pager 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: false, PromptPattern: `(?m)[>#]\s*$`},
	"panos":    {Name: "panos", DisablePager: "set cli pager off", ConfigEnter: "configure", ConfigExit: "commit\nexit", DoPrefix: false, PromptPattern: `(?m)[\w.\-@]+[>#]\s*$`},
	"vyos":     {Name: "vyos", DisablePager: "terminal length 0", ConfigEnter: "configure", ConfigExit: "commit\nsave\nexit", DoPrefix: false, PromptPattern: `(?m)[\w.\-@:~\s/]+[$#]\s*$`},
	"mikrotik": {Name: "mikrotik", DisablePager: "", ConfigEnter: "", ConfigExit: "", DoPrefix: false, PromptPattern: `(?m)\[[\w.\-@/ ]+\]\s*>\s*$`},
	"linux":    {Name: "linux", DisablePager: "", ConfigEnter: "", ConfigExit: "", DoPrefix: false, PromptPattern: `(?m)(?:[\w.\-]+@[\w.\-]+:[^\r\n]*|\[[\w.\-]+@[\w.\-]+ [^\]]+\]|[\w.\-]+:[~\/][^\r\n]*)[#$]\s*$`},
	"iol":      {Name: "iol", DisablePager: "terminal length 0", EnableCmd: "enable", ConfigEnter: "configure terminal", ConfigExit: "end", DoPrefix: true, PromptPattern: `(?m)[\w.\-]+(\([\w\-]+\))?[#>]\s*$`},
}

// ResolveDriver maps template name or explicit driver into a DriverProfile.
func ResolveDriver(driver, template string) DriverProfile {
	d := strings.ToLower(strings.TrimSpace(driver))
	if d != "" && d != "auto" {
		if p, ok := Drivers[d]; ok {
			return p
		}
	}
	t := strings.ToLower(template)
	switch {
	case strings.Contains(t, "nxos") || strings.Contains(t, "titanium"):
		return Drivers["nxos"]
	case strings.Contains(t, "xrv") || strings.Contains(t, "xrd"):
		return Drivers["iosxr"]
	case strings.Contains(t, "veos") || strings.Contains(t, "ceos"):
		return Drivers["eos"]
	case strings.Contains(t, "junos") || strings.Contains(t, "vmx") || strings.Contains(t, "vsrx") || strings.Contains(t, "vqfx"):
		return Drivers["junos"]
	case strings.Contains(t, "srlinux") || strings.Contains(t, "srl"):
		return Drivers["srl"]
	case strings.Contains(t, "asav") || strings.Contains(t, "asa"):
		return Drivers["asa"]
	case strings.Contains(t, "ftd"):
		return Drivers["ftd"]
	case strings.Contains(t, "palo") || strings.Contains(t, "pan"):
		return Drivers["panos"]
	case strings.Contains(t, "vyos"):
		return Drivers["vyos"]
	case strings.Contains(t, "mikrotik"):
		return Drivers["mikrotik"]
	case strings.Contains(t, "iol"):
		return Drivers["iol"]
	case strings.Contains(t, "c8000") || strings.Contains(t, "csr") || strings.Contains(t, "cat9") || strings.Contains(t, "c9800"):
		return Drivers["iosxe"]
	case strings.Contains(t, "linux") || strings.Contains(t, "ubuntu") || strings.Contains(t, "alpine") || strings.Contains(t, "docker") || strings.Contains(t, "cvap") || strings.Contains(t, "wifi"):
		return Drivers["linux"]
	default:
		return Drivers["ios"]
	}
}

// Request represents one POST /api/v2/sessions/{sid}/nodes/{nid}/cli call.
type Request struct {
	SessionID string   `json:"session_id,omitempty"`
	NodeID    string   `json:"node_id,omitempty"`
	Target    string   `json:"target,omitempty"` // console.sock path or host:port
	Template  string   `json:"template,omitempty"`
	Driver    string   `json:"driver,omitempty"`
	Mode      string   `json:"mode,omitempty"`  // exec | config | shell
	Parse     string   `json:"parse,omitempty"` // none | textfsm | auto
	Commands       []string `json:"commands"`
	TimeoutS       int      `json:"timeout_s,omitempty"`
	Async          bool     `json:"async,omitempty"`
	EnablePassword string   `json:"enable_password,omitempty"`
}

// CommandResult captures output of a single CLI command.
type CommandResult struct {
	Cmd        string `json:"cmd"`
	Raw        string `json:"raw"`
	Parsed     any    `json:"parsed,omitempty"`
	DurationMs int64  `json:"duration_ms"`
	Error      string `json:"error,omitempty"`
}

// Job tracks an async or sync CLI execution with cancellation and progress streaming.
type Job struct {
	ID         string          `json:"id"`
	SessionID  string          `json:"session_id"`
	NodeID     string          `json:"node_id"`
	Driver     string          `json:"driver"`
	Mode       string          `json:"mode"`
	Status     string          `json:"status"` // queued | running | completed | failed | cancelled
	CreatedAt  int64           `json:"created_at"`
	FinishedAt int64           `json:"finished_at,omitempty"`
	Results    []CommandResult `json:"results"`
	Error      string          `json:"error,omitempty"`
	cancel     context.CancelFunc
}

// ExecFunc executes commands over a target (default uses consolemux).
type ExecFunc func(ctx context.Context, req Request, drv DriverProfile, cmd string) (string, error)

// Manager runs sync & async CLI jobs without CML 2.11's 60s 504 cliff.
// When created with NewPersistentManager, job metadata and partial/final results
// are persisted atomically to disk so daemon restarts never silently drop HTTP 202 jobs.
type Manager struct {
	mu           sync.RWMutex
	persistMu    sync.Mutex
	mux          *consolemux.Manager
	execFn       ExecFunc
	customExecFn ExecFunc
	jobs         map[string]*Job
	maxJobs      int
	storePath    string
}

// NewManager creates an in-memory CLI runner backed by shared consolemux.
func NewManager(mux *consolemux.Manager, execFn ExecFunc) *Manager {
	return NewPersistentManager(mux, execFn, "")
}

// NewPersistentManager creates a CLI runner that persists jobs to dataDir/cli-jobs.json when dataDir != "".
func NewPersistentManager(mux *consolemux.Manager, execFn ExecFunc, dataDir string) *Manager {
	m := &Manager{
		mux:     mux,
		jobs:    make(map[string]*Job),
		maxJobs: 256,
	}
	if execFn != nil {
		m.execFn = execFn
		m.customExecFn = execFn
	} else {
		m.execFn = m.execViaConsoleMux
	}
	if strings.TrimSpace(dataDir) != "" {
		_ = os.MkdirAll(dataDir, 0o750)
		m.storePath = filepath.Join(dataDir, "cli-jobs.json")
		m.loadJobs()
	}
	return m
}

func (m *Manager) loadJobs() {
	if m.storePath == "" {
		return
	}
	var list []*Job
	if err := common.ReadJSONFile(m.storePath, &list); err != nil {
		return
	}
	now := time.Now().Unix()
	dirty := false
	m.mu.Lock()
	for _, j := range list {
		if j == nil || j.ID == "" {
			continue
		}
		j.cancel = nil
		if j.Status == "queued" || j.Status == "running" {
			j.Status = "interrupted"
			if j.Error == "" {
				j.Error = "pnet-extd restarted while job was in flight"
			}
			j.FinishedAt = now
			dirty = true
		}
		m.jobs[j.ID] = j
	}
	m.mu.Unlock()
	if dirty {
		m.persistJobs()
	}
}

func (m *Manager) persistJobs() {
	if m.storePath == "" {
		return
	}
	m.persistMu.Lock()
	defer m.persistMu.Unlock()
	m.mu.RLock()
	snap := make([]*Job, 0, len(m.jobs))
	for _, j := range m.jobs {
		snap = append(snap, m.cloneJob(j))
	}
	m.mu.RUnlock()
	sort.Slice(snap, func(i, j int) bool {
		if snap[i].CreatedAt != snap[j].CreatedAt {
			return snap[i].CreatedAt < snap[j].CreatedAt
		}
		return snap[i].ID < snap[j].ID
	})
	if len(snap) > m.maxJobs {
		snap = snap[len(snap)-m.maxJobs:]
	}
	_ = common.AtomicWriteJSON(m.storePath, snap, 0o600)
}

// ValidateCommands rejects control/null injection while preserving valid multi-vendor CLI lines.
func ValidateCommands(cmds []string, mode string) error {
	if len(cmds) == 0 || len(cmds) > 100 {
		return errors.New("commands must contain 1..100 entries")
	}
	if mode == "" {
		mode = "exec"
	}
	if mode != "exec" && mode != "config" && mode != "shell" {
		return errors.New("mode must be exec, config, or shell")
	}
	for _, c := range cmds {
		if len(c) > 2048 || strings.ContainsAny(c, "\x00\x03\x04\x1a") {
			return errors.New("invalid control character or oversized command")
		}
		if strings.TrimSpace(c) == "" {
			return errors.New("empty command not allowed")
		}
	}
	return nil
}

// IsReadOnlyCommand returns true if cmd appears to be a non-mutating inspection command.
func IsReadOnlyCommand(cmd string) bool {
	c := strings.ToLower(strings.TrimSpace(cmd))
	for _, pfx := range []string{"show ", "display ", "ping ", "traceroute ", "cat /proc/", "ip ", "get ", "uname", "hostname"} {
		if strings.HasPrefix(c, pfx) {
			return true
		}
	}
	return c == "show" || c == "pwd" || c == "whoami" || c == "ls"
}

var ansiEscapeRe = regexp.MustCompile("\x1b\\[[0-9;?]*[ -/]*[@-~]|\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)")

func stripANSI(s string) string {
	return ansiEscapeRe.ReplaceAllString(s, "")
}

type iacFilter struct {
	state int // 0=normal, 1=IAC, 2=IAC+cmd(WILL/WONT/DO/DONT), 3=SB, 4=SB+IAC
	cmd   byte
}

func (f *iacFilter) Process(in []byte) (clean []byte, replies []byte) {
	clean = make([]byte, 0, len(in))
	for _, b := range in {
		switch f.state {
		case 0:
			if b == 0xff {
				f.state = 1
			} else {
				clean = append(clean, b)
			}
		case 1:
			switch b {
			case 0xff:
				clean = append(clean, 0xff)
				f.state = 0
			case 251, 252, 253, 254:
				f.cmd = b
				f.state = 2
			case 250: // SB
				f.state = 3
			default:
				f.state = 0
			}
		case 2:
			switch f.cmd {
			case 251: // WILL -> DONT (254)
				replies = append(replies, 0xff, 254, b)
			case 253: // DO -> WONT (252)
				replies = append(replies, 0xff, 252, b)
			}
			f.state = 0
		case 3:
			if b == 0xff {
				f.state = 4
			}
		case 4:
			if b == 240 { // SE
				f.state = 0
			} else if b != 0xff {
				f.state = 3
			}
		}
	}
	return clean, replies
}

// filterTelnetIAC removes telnet control sequences (0xff) and returns refusal bytes to write back.
func filterTelnetIAC(in []byte) (clean []byte, replies []byte) {
	var f iacFilter
	return f.Process(in)
}

func sendAndWaitPrompt(ctx context.Context, sub *consolemux.Subscriber, promptRe *regexp.Regexp, cmd string, timeout time.Duration, iac *iacFilter) (string, error) {
	if _, err := sub.Write([]byte(cmd + "\r")); err != nil {
		return "", err
	}
	var out strings.Builder
	deadline := time.After(timeout)
	for {
		select {
		case chunk, ok := <-sub.Ch:
			if !ok {
				return cleanCLIOutput(out.String(), cmd), nil
			}
			if iac != nil {
				cl, rep := iac.Process(chunk)
				if len(rep) > 0 {
					_, _ = sub.Write(rep)
				}
				chunk = cl
			}
			out.Write(chunk)
			cur := stripANSI(out.String())
			// Require at least one newline so an echoed command line or leftover prompt cannot match prematurely.
			if strings.Contains(cur, "\n") && promptRe.MatchString(cur) {
				return cleanCLIOutput(cur, cmd), nil
			}
		case <-deadline:
			return cleanCLIOutput(out.String(), cmd), errors.New("command timed out waiting for prompt")
		case <-ctx.Done():
			return cleanCLIOutput(out.String(), cmd), ctx.Err()
		}
	}
}

var passwordPromptRe = regexp.MustCompile(`(?i)password:\s*$`)

func ensurePrivilegedExec(ctx context.Context, sub *consolemux.Subscriber, promptRe *regexp.Regexp, req Request, drv DriverProfile, timeout time.Duration, iac *iacFilter, initial string) error {
	if strings.TrimSpace(drv.EnableCmd) == "" {
		return nil
	}
	probeTimeout := 4 * time.Second
	if timeout > 0 && timeout < probeTimeout {
		probeTimeout = timeout
	}
	readUntil := func(cmd string, re *regexp.Regexp, to time.Duration) (string, error) {
		if _, err := sub.Write([]byte(cmd + "\r")); err != nil {
			return "", err
		}
		var out strings.Builder
		deadline := time.After(to)
		for {
			select {
			case chunk, ok := <-sub.Ch:
				if !ok {
					return stripANSI(out.String()), errors.New("console closed")
				}
				if iac != nil {
					cl, rep := iac.Process(chunk)
					if len(rep) > 0 {
						_, _ = sub.Write(rep)
					}
					chunk = cl
				}
				out.Write(chunk)
				cur := stripANSI(out.String())
				if re.MatchString(cur) {
					return cur, nil
				}
			case <-deadline:
				return stripANSI(out.String()), errors.New("timed out waiting for prompt during enable escalation")
			case <-ctx.Done():
				return stripANSI(out.String()), ctx.Err()
			}
		}
	}

	trimmed := strings.TrimSpace(initial)
	if !promptRe.MatchString(initial) {
		var err error
		initial, err = readUntil("", promptRe, probeTimeout)
		if err != nil {
			return err
		}
		trimmed = strings.TrimSpace(initial)
	}
	if strings.HasSuffix(trimmed, "#") {
		return nil
	}
	if !strings.HasSuffix(trimmed, ">") {
		return nil
	}
	enableOrPassRe := regexp.MustCompile(`(?i)(?:password:\s*$|` + drv.PromptPattern + `)`)
	out, err := readUntil(drv.EnableCmd, enableOrPassRe, probeTimeout)
	if err != nil {
		return fmt.Errorf("failed to escalate via %q: %w", drv.EnableCmd, err)
	}
	if passwordPromptRe.MatchString(strings.TrimSpace(out)) {
		if req.EnablePassword == "" {
			// Best-effort abort back to prompt and report clearly.
			_, _ = sub.Write([]byte("\r"))
			drainBriefly(sub, 150*time.Millisecond, iac)
			return errors.New("enable password required to escalate from '>' to '#'")
		}
		out, err = readUntil(req.EnablePassword, enableOrPassRe, probeTimeout)
		if err != nil {
			return fmt.Errorf("enable password failed: %w", err)
		}
	}
	if !strings.HasSuffix(strings.TrimSpace(out), "#") {
		return fmt.Errorf("could not reach privileged '#' prompt after %q", drv.EnableCmd)
	}
	return nil
}

func (m *Manager) execConfigBatch(ctx context.Context, job *Job, req Request, drv DriverProfile, wantParse bool) error {
	if m.mux == nil {
		return errors.New("consolemux unavailable")
	}
	if req.Target == "" {
		return errors.New("console target unavailable (is node running?)")
	}
	sub, err := m.mux.Subscribe(ctx, req.Target, "clirunner-"+common.RandomHex(4), false)
	if err != nil {
		return err
	}
	defer sub.Close()
	unlock, err := sub.AcquireWrite(ctx)
	if err != nil {
		return err
	}
	defer unlock()

	promptRe, err := regexp.Compile(drv.PromptPattern)
	if err != nil {
		promptRe = regexp.MustCompile(`[#>$]\s*$`)
	}
	var iac *iacFilter
	if strings.Contains(req.Target, ":") {
		iac = &iacFilter{}
	}
	cmdTimeout := time.Duration(maxInt(req.TimeoutS, 15)) * time.Second
	drained := drainBriefly(sub, 180*time.Millisecond, iac)
	if drv.EnableCmd != "" {
		if err := ensurePrivilegedExec(ctx, sub, promptRe, req, drv, cmdTimeout, iac, drained); err != nil {
			return err
		}
	}
	if drv.DisablePager != "" {
		_, _ = sub.Write([]byte(drv.DisablePager + "\r"))
		drainBriefly(sub, 250*time.Millisecond, iac)
	}
	inConfig := false
	if strings.TrimSpace(drv.ConfigEnter) != "" {
		enterOut, err := sendAndWaitPrompt(ctx, sub, promptRe, drv.ConfigEnter, cmdTimeout, iac)
		if err != nil {
			return fmt.Errorf("enter config mode (%q): %w", drv.ConfigEnter, err)
		}
		if strings.Contains(enterOut, "% Invalid input") ||
			strings.Contains(enterOut, "% Unknown command") ||
			strings.Contains(enterOut, "Translating ") {
			return fmt.Errorf("enter config mode (%q) rejected: %s", drv.ConfigEnter, enterOut)
		}
		inConfig = true
	}
	// Always attempt graceful ConfigExit (split on \n for multi-line exits like iosxr/srl/panos) when entered.
	defer func() {
		if !inConfig || strings.TrimSpace(drv.ConfigExit) == "" {
			return
		}
		exitCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		for _, exitLine := range strings.Split(drv.ConfigExit, "\n") {
			exitLine = strings.TrimSpace(exitLine)
			if exitLine == "" {
				continue
			}
			_, _ = sendAndWaitPrompt(exitCtx, sub, promptRe, exitLine, 10*time.Second, iac)
		}
	}()

	for _, cmd := range req.Commands {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		sendCmd := cmd
		trimmedLow := strings.ToLower(strings.TrimSpace(cmd))
		if drv.DoPrefix && (strings.HasPrefix(trimmedLow, "show ") || strings.HasPrefix(trimmedLow, "ping ") || strings.HasPrefix(trimmedLow, "traceroute ")) {
			sendCmd = "do " + cmd
		}
		start := time.Now()
		raw, rerr := sendAndWaitPrompt(ctx, sub, promptRe, sendCmd, cmdTimeout, iac)
		res := CommandResult{
			Cmd:        cmd,
			Raw:        raw,
			DurationMs: time.Since(start).Milliseconds(),
		}
		if rerr != nil {
			res.Error = rerr.Error()
		} else if wantParse {
			if p := ParseOutput(drv.Name, cmd, raw); p != nil {
				res.Parsed = p
			}
		}
		m.mu.Lock()
		job.Results = append(job.Results, res)
		m.mu.Unlock()
		m.persistJobs()
	}
	return nil
}

func (m *Manager) execViaConsoleMux(ctx context.Context, req Request, drv DriverProfile, cmd string) (string, error) {
	if m.mux == nil {
		return "", errors.New("consolemux unavailable")
	}
	if req.Target == "" {
		return "", errors.New("console target unavailable (is node running?)")
	}
	sub, err := m.mux.Subscribe(ctx, req.Target, "clirunner-"+common.RandomHex(4), false)
	if err != nil {
		return "", err
	}
	defer sub.Close()
	unlock, err := sub.AcquireWrite(ctx)
	if err != nil {
		return "", err
	}
	defer unlock()

	promptRe, err := regexp.Compile(drv.PromptPattern)
	if err != nil {
		promptRe = regexp.MustCompile(`[#>$]\s*$`)
	}
	var iac *iacFilter
	if strings.Contains(req.Target, ":") {
		iac = &iacFilter{}
	}
	// Drain any stale buffered banner/prompt bytes before sending commands.
	drained := drainBriefly(sub, 180*time.Millisecond, iac)
	cmdTimeout := time.Duration(maxInt(req.TimeoutS, 15)) * time.Second
	if drv.EnableCmd != "" && req.Mode != "shell" {
		_ = ensurePrivilegedExec(ctx, sub, promptRe, req, drv, cmdTimeout, iac, drained)
	}
	if drv.DisablePager != "" && req.Mode != "shell" {
		_, _ = sub.Write([]byte(drv.DisablePager + "\r"))
		drainBriefly(sub, 250*time.Millisecond, iac)
	}
	return sendAndWaitPrompt(ctx, sub, promptRe, cmd, cmdTimeout, iac)
}

func drainBriefly(sub *consolemux.Subscriber, d time.Duration, iac *iacFilter) string {
	var out strings.Builder
	t := time.NewTimer(d)
	defer t.Stop()
	for {
		select {
		case chunk, ok := <-sub.Ch:
			if !ok {
				return stripANSI(out.String())
			}
			if iac != nil {
				cl, rep := iac.Process(chunk)
				if len(rep) > 0 {
					_, _ = sub.Write(rep)
				}
				chunk = cl
			}
			out.Write(chunk)
		case <-t.C:
			return stripANSI(out.String())
		}
	}
}

func cleanCLIOutput(raw, cmd string) string {
	s := strings.ReplaceAll(stripANSI(raw), "\r", "")
	lines := strings.Split(s, "\n")
	if len(lines) > 0 && strings.Contains(lines[0], cmd) {
		lines = lines[1:]
	}
	if len(lines) > 0 {
		last := strings.TrimSpace(lines[len(lines)-1])
		if strings.HasSuffix(last, "#") || strings.HasSuffix(last, ">") || strings.HasSuffix(last, "$") {
			lines = lines[:len(lines)-1]
		}
	}
	return strings.TrimSpace(strings.Join(lines, "\n"))
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

// Submit starts a CLI execution job (always async internally; caller decides whether to wait).
func (m *Manager) Submit(req Request) (*Job, error) {
	mode := strings.ToLower(strings.TrimSpace(req.Mode))
	if mode == "" {
		mode = "exec"
	}
	if err := ValidateCommands(req.Commands, mode); err != nil {
		return nil, err
	}
	drv := ResolveDriver(req.Driver, req.Template)
	timeoutS := req.TimeoutS
	if timeoutS <= 0 {
		timeoutS = 120
	}
	if timeoutS > 1800 {
		timeoutS = 1800
	}
	req.Mode = mode
	req.TimeoutS = timeoutS

	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(timeoutS)*time.Second)
	job := &Job{
		ID:        "job_" + common.RandomHex(8),
		SessionID: req.SessionID,
		NodeID:    req.NodeID,
		Driver:    drv.Name,
		Mode:      mode,
		Status:    "queued",
		CreatedAt: time.Now().Unix(),
		Results:   make([]CommandResult, 0, len(req.Commands)),
		cancel:    cancel,
	}

	m.mu.Lock()
	if len(m.jobs) >= m.maxJobs {
		for k, v := range m.jobs {
			if v.Status != "running" && v.Status != "queued" {
				delete(m.jobs, k)
				if len(m.jobs) < m.maxJobs {
					break
				}
			}
		}
	}
	m.jobs[job.ID] = job
	out := m.cloneJob(job)
	m.mu.Unlock()
	m.persistJobs()

	go m.runJob(ctx, job, req, drv)
	return out, nil
}

func (m *Manager) runJob(ctx context.Context, job *Job, req Request, drv DriverProfile) {
	defer job.cancel()
	m.mu.Lock()
	if job.Status == "cancelled" {
		m.mu.Unlock()
		return
	}
	job.Status = "running"
	m.mu.Unlock()
	m.persistJobs()

	wantParse := req.Parse == "textfsm" || req.Parse == "auto"
	if req.Mode == "config" && m.customExecFn == nil {
		if err := m.execConfigBatch(ctx, job, req, drv, wantParse); err != nil {
			m.mu.Lock()
			if job.Status != "cancelled" {
				if errors.Is(err, context.Canceled) {
					job.Status = "cancelled"
				} else {
					job.Status = "failed"
					job.Error = err.Error()
				}
				job.FinishedAt = time.Now().Unix()
			}
			m.mu.Unlock()
			m.persistJobs()
			return
		}
		m.mu.Lock()
		if job.Status != "cancelled" {
			job.Status = "completed"
			job.FinishedAt = time.Now().Unix()
		}
		m.mu.Unlock()
		m.persistJobs()
		return
	}

	for _, cmd := range req.Commands {
		if ctx.Err() != nil {
			m.mu.Lock()
			if errors.Is(ctx.Err(), context.Canceled) {
				job.Status = "cancelled"
			} else {
				job.Status = "failed"
				job.Error = ctx.Err().Error()
			}
			job.FinishedAt = time.Now().Unix()
			m.mu.Unlock()
			m.persistJobs()
			return
		}
		start := time.Now()
		raw, err := m.execFn(ctx, req, drv, cmd)
		res := CommandResult{
			Cmd:        cmd,
			Raw:        raw,
			DurationMs: time.Since(start).Milliseconds(),
		}
		if err != nil {
			res.Error = err.Error()
		} else if wantParse {
			if p := ParseOutput(drv.Name, cmd, raw); p != nil {
				res.Parsed = p
			}
		}
		m.mu.Lock()
		job.Results = append(job.Results, res)
		m.mu.Unlock()
		m.persistJobs()
	}

	m.mu.Lock()
	if job.Status != "cancelled" {
		job.Status = "completed"
		job.FinishedAt = time.Now().Unix()
	}
	m.mu.Unlock()
	m.persistJobs()
}

// Get returns a snapshot copy of a job.
func (m *Manager) Get(id string) (*Job, bool) {
	m.mu.RLock()
	defer m.mu.RUnlock()
	j, ok := m.jobs[strings.TrimSpace(id)]
	if !ok {
		return nil, false
	}
	return m.cloneJob(j), true
}

// List returns persisted/in-memory jobs newest-first, optionally filtered by sessionID and status.
func (m *Manager) List(sessionID, statusFilter string, limit int) []*Job {
	if limit <= 0 {
		limit = 50
	}
	if limit > m.maxJobs {
		limit = m.maxJobs
	}
	sid := strings.TrimSpace(sessionID)
	st := strings.ToLower(strings.TrimSpace(statusFilter))
	m.mu.RLock()
	out := make([]*Job, 0, len(m.jobs))
	for _, j := range m.jobs {
		if sid != "" && j.SessionID != sid {
			continue
		}
		if st != "" && strings.ToLower(j.Status) != st {
			continue
		}
		out = append(out, m.cloneJob(j))
	}
	m.mu.RUnlock()
	sort.Slice(out, func(i, j int) bool {
		if out[i].CreatedAt != out[j].CreatedAt {
			return out[i].CreatedAt > out[j].CreatedAt
		}
		return out[i].ID > out[j].ID
	})
	if len(out) > limit {
		out = out[:limit]
	}
	return out
}

// Wait blocks until job finishes or ctx expires (used for sync requests up to waitLimit).
func (m *Manager) Wait(ctx context.Context, id string) (*Job, bool) {
	t := time.NewTicker(15 * time.Millisecond)
	defer t.Stop()
	for {
		j, ok := m.Get(id)
		if !ok {
			return nil, false
		}
		if j.Status == "completed" || j.Status == "failed" || j.Status == "cancelled" {
			return j, true
		}
		select {
		case <-ctx.Done():
			return j, false
		case <-t.C:
		}
	}
}

// Cancel terminates an in-flight job.
func (m *Manager) Cancel(id string) bool {
	m.mu.Lock()
	j, ok := m.jobs[strings.TrimSpace(id)]
	if !ok || j.cancel == nil {
		m.mu.Unlock()
		return false
	}
	j.cancel()
	j.Status = "cancelled"
	j.FinishedAt = time.Now().Unix()
	m.mu.Unlock()
	m.persistJobs()
	return true
}

func (m *Manager) cloneJob(j *Job) *Job {
	cp := *j
	cp.cancel = nil
	cp.Results = append([]CommandResult(nil), j.Results...)
	return &cp
}

var (
	ipIntfRe = regexp.MustCompile(`^(\S+)\s+(\d+\.\d+\.\d+\.\d+|unassigned)\s+\S+\s+\S+\s+(up|down|administratively down)\s+(up|down)`)
	ospfRe   = regexp.MustCompile(`^(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)`)
	bgpSumRe  = regexp.MustCompile(`^(\d+\.\d+\.\d+\.\d+|[0-9a-fA-F:]+)\s+4\s+(\d+)\s+(\d+)\s+(\d+)\s+\S+\s+\S+\s+\S+\s+(\S+)\s+(\S+)`)
	showVerRe = regexp.MustCompile(`(?i)\b(?:version[,:]?|junos:)\s+([0-9][0-9A-Za-z._()\-]*)`)
)

// ParseOutput provides zero-dependency structured JSON parsing for common multi-vendor show commands.
func ParseOutput(driver, cmd, raw string) any {
	c := strings.ToLower(strings.TrimSpace(cmd))
	lines := strings.Split(strings.ReplaceAll(raw, "\r", ""), "\n")
	switch {
	case strings.Contains(c, "ip interface brief") || strings.Contains(c, "int br"):
		rows := []map[string]string{}
		for _, ln := range lines {
			if m := ipIntfRe.FindStringSubmatch(strings.TrimSpace(ln)); m != nil {
				rows = append(rows, map[string]string{"interface": m[1], "ip": m[2], "status": m[3], "protocol": m[4]})
			}
		}
		if len(rows) > 0 {
			return rows
		}
	case strings.Contains(c, "ospf neighbor"):
		rows := []map[string]string{}
		for _, ln := range lines {
			if m := ospfRe.FindStringSubmatch(strings.TrimSpace(ln)); m != nil {
				rows = append(rows, map[string]string{"neighbor_id": m[1], "priority": m[2], "state": m[3], "dead_time": m[4], "address": m[5], "interface": m[6]})
			}
		}
		if len(rows) > 0 {
			return rows
		}
	case strings.Contains(c, "bgp") && strings.Contains(c, "sum"):
		rows := []map[string]string{}
		for _, ln := range lines {
			if m := bgpSumRe.FindStringSubmatch(strings.TrimSpace(ln)); m != nil {
				rows = append(rows, map[string]string{"neighbor": m[1], "as": m[2], "msg_rcvd": m[3], "msg_sent": m[4], "up_down": m[5], "state_pfx": m[6]})
			}
		}
		if len(rows) > 0 {
			return rows
		}
	case strings.Contains(c, "show version"):
		kv := map[string]string{"driver": driver}
		for _, ln := range lines {
			if strings.Contains(ln, "uptime is") {
				kv["uptime_line"] = strings.TrimSpace(ln)
			}
			if m := showVerRe.FindStringSubmatch(ln); m != nil && kv["version"] == "" {
				kv["version"] = m[1]
			}
		}
		return kv
	}
	return fmt.Sprintf("raw_lines:%d", len(lines))
}
