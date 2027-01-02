package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os/exec"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/common"
)

const (
	aclSyslogMaxLines   = 2000
	aclSyslogMaxSec     = 60
	aclDecodeScriptPath = "/opt/unetlab/scripts/pnet_acldecode.py"
)

var (
	pnetlabDBPath  = "/var/lib/pnetlab/db/pnetlab.db"
	sqliteQueryFn  = func(ctx context.Context, dbPath, q string) (string, error) {
		out, err := exec.CommandContext(ctx, "sqlite3", "-readonly", dbPath, q).Output()
		return strings.TrimSpace(string(out)), err
	}
	telPromptRe    = regexp.MustCompile(`(?m)[A-Za-z0-9][\w.\-]*(\([\w.\-]+\))?[#>]\s*$`)
	telCfgPromptRe = regexp.MustCompile(`\([\w.\-]+\)#[\s\x00]*$`)
	vpcsPromptRe   = regexp.MustCompile(`(?m)[A-Za-z0-9_\-]+>\s*$`)
	ansiCleanRe    = regexp.MustCompile("\x1b\\[[0-9;?]*[ -/]*[@-~]|\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)")
	iosSyslogRe    = regexp.MustCompile(`(?i)%SEC-6-IPACCESSLOG(?:P|NP):\s+list\s+(\S+)\s+(permitted|denied)\s+(\S+)\s+(\d{1,3}(?:\.\d{1,3}){3})(?:\((\d+)\))?\s*->\s*(\d{1,3}(?:\.\d{1,3}){3})(?:\((\d+)\))?,\s*(\d+)\s+packet`)
	asaSyslogRe    = regexp.MustCompile(`(?i)%ASA-\d-106\d+:\s+(Deny|Permit)\s+(\S+)\s+src\s+\S+:(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d+))?\s+dst\s+\S+:(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d+))?`)
	iptSyslogRe    = regexp.MustCompile(`(?i)SRC=(\d{1,3}(?:\.\d{1,3}){3})\s+DST=(\d{1,3}(?:\.\d{1,3}){3}).*?PROTO=(\S+)(?:.*?SPT=(\d+))?(?:.*?DPT=(\d+))?`)
	ipv4SimpleRe   = regexp.MustCompile(`^\d{1,3}(?:\.\d{1,3}){3}$`)
	aclNameSafeRe  = regexp.MustCompile(`^[A-Za-z0-9_.\-]{1,64}$`)
	aclSyslogMgr   = &aclSyslogManager{}
)

type aclSyslogLine struct {
	Seq  int    `json:"seq"`
	Ts   int64  `json:"ts"`
	From string `json:"from"`
	Raw  string `json:"raw"`
}

type aclSyslogHit struct {
	ACLName string `json:"acl_name"`
	Action  string `json:"action"`
	Proto   string `json:"proto"`
	SrcIP   string `json:"src_ip"`
	Sport   *int   `json:"sport,omitempty"`
	DstIP   string `json:"dst_ip"`
	Dport   *int   `json:"dport,omitempty"`
	Count   int    `json:"count"`
	Ts      int64  `json:"ts"`
	From    string `json:"from"`
	Raw     string `json:"raw"`
}

type pushedNodeRevert struct {
	NodeID       string
	NodeName     string
	Addr         string
	OSHint       string
	HostIP       string
	Port         int
	HadHostLine  bool
	HadTrapLine  bool
	OrigTrapLine string
}

func iosLoggingHostLine(ip string, port int) string {
	if port != 0 && port != 514 {
		return fmt.Sprintf("logging host %s transport udp port %d", ip, port)
	}
	return "logging host " + ip
}

type aclSyslogSession struct {
	mu            sync.Mutex
	stopOnce      sync.Once
	stopDone      chan struct{}
	active        bool
	sessionID     string
	port          int
	hostIPs       []string
	bridgeIP      string
	startedAt     time.Time
	expiresAt     time.Time
	conn          *net.UDPConn
	cancel        context.CancelFunc
	wg            sync.WaitGroup
	lines         []aclSyslogLine
	hits          []aclSyslogHit
	nextSeq       int
	truncated     bool
	pushed        []pushedNodeRevert
	revertedNodes []string
	revertWarns   []string
}

type aclSyslogManager struct {
	mu   sync.Mutex
	sess *aclSyslogSession
}

func (m *aclSyslogManager) closeAll(srv *server) {
	m.mu.Lock()
	s := m.sess
	m.sess = nil
	m.mu.Unlock()
	if s != nil {
		s.stop(srv)
	}
}

func listHostIPv4s() []string {
	type cand struct {
		ip   string
		rank int
	}
	var cands []cand
	ifaces, err := net.Interfaces()
	if err != nil {
		return nil
	}
	for _, ifc := range ifaces {
		if ifc.Flags&net.FlagUp == 0 || ifc.Flags&net.FlagLoopback != 0 {
			continue
		}
		name := strings.ToLower(ifc.Name)
		rank := 2
		switch {
		case name == "pnet0" || name == "eth0" || name == "ens3" || strings.HasPrefix(name, "enp"):
			rank = 0
		case strings.HasPrefix(name, "pnet"):
			rank = 1
		case strings.HasPrefix(name, "nat") || strings.HasPrefix(name, "docker"):
			rank = 3
		}
		// Demote interfaces that are UP administratively but lack carrier (FlagRunning)
		if ifc.Flags&net.FlagRunning == 0 {
			rank += 10
		}
		addrs, err := ifc.Addrs()
		if err != nil {
			continue
		}
		for _, a := range addrs {
			ipn, ok := a.(*net.IPNet)
			if !ok || ipn.IP == nil {
				continue
			}
			v4 := ipn.IP.To4()
			if v4 == nil || v4.IsLoopback() {
				continue
			}
			cands = append(cands, cand{ip: v4.String(), rank: rank})
		}
	}
	sort.Slice(cands, func(i, j int) bool {
		if cands[i].rank != cands[j].rank {
			return cands[i].rank < cands[j].rank
		}
		return cands[i].ip < cands[j].ip
	})
	out := make([]string, 0, len(cands))
	seen := make(map[string]bool)
	for _, c := range cands {
		if !seen[c.ip] {
			seen[c.ip] = true
			out = append(out, c.ip)
		}
	}
	return out
}

func parseSyslogHit(from string, ts int64, raw string) *aclSyslogHit {
	if m := iosSyslogRe.FindStringSubmatch(raw); m != nil {
		act := "deny"
		if strings.HasPrefix(strings.ToLower(m[2]), "perm") {
			act = "permit"
		}
		var sp, dp *int
		if m[5] != "" {
			v, _ := strconv.Atoi(m[5])
			sp = &v
		}
		if m[7] != "" {
			v, _ := strconv.Atoi(m[7])
			dp = &v
		}
		cnt, _ := strconv.Atoi(m[8])
		return &aclSyslogHit{
			ACLName: m[1], Action: act, Proto: strings.ToLower(m[3]),
			SrcIP: m[4], Sport: sp, DstIP: m[6], Dport: dp,
			Count: cnt, Ts: ts, From: from, Raw: raw,
		}
	}
	if m := asaSyslogRe.FindStringSubmatch(raw); m != nil {
		act := "deny"
		if strings.EqualFold(m[1], "permit") {
			act = "permit"
		}
		var sp, dp *int
		if m[4] != "" {
			v, _ := strconv.Atoi(m[4])
			sp = &v
		}
		if m[6] != "" {
			v, _ := strconv.Atoi(m[6])
			dp = &v
		}
		return &aclSyslogHit{
			Action: act, Proto: strings.ToLower(m[2]),
			SrcIP: m[3], Sport: sp, DstIP: m[5], Dport: dp,
			Count: 1, Ts: ts, From: from, Raw: raw,
		}
	}
	if m := iptSyslogRe.FindStringSubmatch(raw); m != nil {
		low := strings.ToLower(raw)
		if strings.Contains(low, "deny") || strings.Contains(low, "drop") || strings.Contains(low, "acl") || strings.Contains(low, "permit") {
			act := "permit"
			if strings.Contains(low, "deny") || strings.Contains(low, "drop") {
				act = "deny"
			}
			var sp, dp *int
			if m[4] != "" {
				v, _ := strconv.Atoi(m[4])
				sp = &v
			}
			if m[5] != "" {
				v, _ := strconv.Atoi(m[5])
				dp = &v
			}
			return &aclSyslogHit{
				ACLName: "iptables", Action: act, Proto: strings.ToLower(m[3]),
				SrcIP: m[1], Sport: sp, DstIP: m[2], Dport: dp,
				Count: 1, Ts: ts, From: from, Raw: raw,
			}
		}
	}
	return nil
}

// resolveOSHint classifies PNetLab template strings into supported device-table OS families.
func resolveOSHint(tmpl, ntype string) (osHint string, supported bool) {
	t := strings.ToLower(strings.TrimSpace(tmpl))
	nt := strings.ToLower(strings.TrimSpace(ntype))
	switch {
	case strings.Contains(nt, "vpcs") || strings.Contains(t, "vpcs"):
		return "vpcs", true
	case strings.Contains(t, "asav") || strings.Contains(t, "asa"):
		return "asa", true
	case strings.Contains(t, "nxos") || strings.Contains(t, "titanium"):
		return "nxos", true
	case strings.Contains(t, "veos") || strings.Contains(t, "ceos"):
		return "eos", true
	case strings.Contains(t, "iol") || strings.Contains(t, "vios") || strings.Contains(t, "c8000") || strings.Contains(t, "csr") || strings.Contains(t, "cat9") || strings.Contains(t, "c7200") || strings.Contains(t, "c3725") || strings.Contains(t, "ios"):
		return "ios", true
	case strings.Contains(t, "linux") || strings.Contains(t, "ubuntu") || strings.Contains(t, "alpine") || strings.Contains(t, "frr") || strings.Contains(t, "docker") || strings.Contains(nt, "docker"):
		return "linux", true
	default:
		return "wire-only", false
	}
}

func readOnlyTableCommands(osHint string, tables []string) map[string]string {
	want := func(name string) bool {
		if len(tables) == 0 {
			return true
		}
		for _, t := range tables {
			if strings.EqualFold(strings.TrimSpace(t), name) {
				return true
			}
		}
		return false
	}
	cmds := make(map[string]string)
	switch osHint {
	case "ios", "nxos", "eos":
		if want("routes") {
			cmds["routes"] = "show ip route"
		}
		if want("arp") {
			cmds["arp"] = "show ip arp"
		}
		if want("nat") {
			cmds["nat"] = "show ip nat translations"
		}
		if want("acl") {
			cmds["acl"] = "show access-lists"
		}
	case "asa":
		if want("routes") {
			cmds["routes"] = "show route"
		}
		if want("arp") {
			cmds["arp"] = "show arp"
		}
		if want("nat") {
			cmds["nat"] = "show xlate"
		}
		if want("acl") {
			cmds["acl"] = "show access-list"
		}
	case "linux":
		if want("routes") {
			cmds["routes"] = "ip route"
		}
		if want("arp") {
			cmds["arp"] = "ip neigh"
		}
		if want("acl") {
			cmds["acl"] = "nft list ruleset 2>/dev/null || iptables -nvL 2>/dev/null || true"
		}
	case "vpcs":
		if want("routes") {
			cmds["routes"] = "show ip"
		}
		if want("arp") {
			cmds["arp"] = "show arp"
		}
	}
	return cmds
}

func (s *server) resolveNodeConsoleAddr(ctx context.Context, sess *auth.LabSession, node auth.NodeSummary, nodeID string) (string, error) {
	// 1. Prefer node.URL if it explicitly contains telnet://host:port
	if raw := strings.TrimSpace(node.URL); raw != "" {
		if u, err := url.Parse(raw); err == nil && strings.EqualFold(u.Scheme, "telnet") && u.Port() != "" {
			host := u.Hostname()
			if host == "" || host == "0.0.0.0" {
				host = "127.0.0.1"
			}
			return net.JoinHostPort(host, u.Port()), nil
		}
	}
	// 2. Query PNetLab SQLite strictly scoped to sess.Session + nodeID (read-only)
	if sess != nil && sess.Session > 0 {
		nid, err := strconv.Atoi(strings.TrimSpace(nodeID))
		if err == nil && nid > 0 {
			q := fmt.Sprintf("SELECT node_session_port, COALESCE(node_session_host, 0) FROM node_sessions WHERE node_session_lab=%d AND node_session_nid=%d AND node_session_running=1 LIMIT 1;", sess.Session, nid)
			cctx, cancel := context.WithTimeout(ctx, 2*time.Second)
			line, err := sqliteQueryFn(cctx, pnetlabDBPath, q)
			cancel()
			if err == nil && line != "" {
				parts := strings.Split(line, "|")
				if port, perr := strconv.Atoi(strings.TrimSpace(parts[0])); perr == nil && port > 0 && port < 65536 {
					host := "127.0.0.1"
					if len(parts) > 1 {
						hval := strings.TrimSpace(parts[1])
						if hval != "" && hval != "0" && hval != "1" {
							if ipv4SimpleRe.MatchString(hval) {
								host = hval
							} else if hid, herr := strconv.Atoi(hval); herr == nil && hid > 1 {
								hq := fmt.Sprintf("SELECT host_ip FROM hosts WHERE host_id=%d LIMIT 1;", hid)
								hctx, hcancel := context.WithTimeout(ctx, 2*time.Second)
								hip, herr2 := sqliteQueryFn(hctx, pnetlabDBPath, hq)
								hcancel()
								if herr2 == nil && ipv4SimpleRe.MatchString(strings.TrimSpace(hip)) {
									host = strings.TrimSpace(hip)
								} else {
									return "", fmt.Errorf("satellite host %d IP unavailable for node console", hid)
								}
							}
						}
					}
					return net.JoinHostPort(host, strconv.Itoa(port)), nil
				}
			}
		}
	}
	return "", errors.New("node console port unavailable (is node running?)")
}

// filterTelnetIAC removes telnet control sequences (0xff) and returns refusal bytes to write back.
func filterTelnetIAC(in []byte) (clean []byte, replies []byte) {
	clean = make([]byte, 0, len(in))
	i := 0
	for i < len(in) {
		if in[i] != 0xff {
			clean = append(clean, in[i])
			i++
			continue
		}
		if i+1 >= len(in) {
			break
		}
		cmd := in[i+1]
		switch cmd {
		case 0xff:
			clean = append(clean, 0xff)
			i += 2
		case 251, 252: // WILL, WONT -> reply DONT (254)
			if i+2 < len(in) {
				if cmd == 251 {
					replies = append(replies, 0xff, 254, in[i+2])
				}
				i += 3
			} else {
				i += 2
			}
		case 253, 254: // DO, DONT -> reply WONT (252)
			if i+2 < len(in) {
				if cmd == 253 {
					replies = append(replies, 0xff, 252, in[i+2])
				}
				i += 3
			} else {
				i += 2
			}
		case 250: // SB ... IAC SE
			j := i + 2
			for j+1 < len(in) && !(in[j] == 0xff && in[j+1] == 240) {
				j++
			}
			i = j + 2
		default:
			i += 2
		}
	}
	return clean, replies
}

func cleanTelnetOutput(raw, cmd string) string {
	s := strings.ReplaceAll(ansiCleanRe.ReplaceAllString(raw, ""), "\r", "")
	lines := strings.Split(s, "\n")
	// Drop echoed command line (including optional `do ` prefix)
	if len(lines) > 0 && (strings.Contains(lines[0], cmd) || strings.TrimSpace(lines[0]) == "") {
		lines = lines[1:]
	}
	if len(lines) > 0 && strings.Contains(lines[0], cmd) {
		lines = lines[1:]
	}
	for len(lines) > 0 {
		last := strings.TrimSpace(lines[len(lines)-1])
		if last == "" || strings.HasSuffix(last, "#") || strings.HasSuffix(last, ">") || strings.HasSuffix(last, "$") {
			lines = lines[:len(lines)-1]
			continue
		}
		break
	}
	return strings.TrimSpace(strings.Join(lines, "\n"))
}

// runConsoleBatchMux executes commands sequentially over ConsoleMux so web consoles never collide.
var runConsoleBatchHook func(srv *server, ctx context.Context, addr, osHint string, cmds []string, configMode bool) (map[string]string, error)

func (s *server) runConsoleBatchMux(ctx context.Context, addr, osHint string, cmds []string, configMode bool) (map[string]string, error) {
	if runConsoleBatchHook != nil {
		return runConsoleBatchHook(s, ctx, addr, osHint, cmds, configMode)
	}
	results := make(map[string]string, len(cmds))
	if s.apiv2 == nil || s.apiv2.ConsoleMux == nil {
		return results, errors.New("consolemux unavailable")
	}
	sub, err := s.apiv2.ConsoleMux.Subscribe(ctx, addr, "dt-"+common.RandomHex(4), false)
	if err != nil {
		return results, err
	}
	defer sub.Close()
	unlock, err := sub.AcquireWrite(ctx)
	if err != nil {
		return results, err
	}
	defer unlock()

	drainAndReply := func(d time.Duration) string {
		var buf bytes.Buffer
		timer := time.NewTimer(d)
		defer timer.Stop()
		for {
			select {
			case chunk, ok := <-sub.Ch:
				if !ok {
					return buf.String()
				}
				cl, rep := filterTelnetIAC(chunk)
				if len(rep) > 0 {
					_, _ = sub.Write(rep)
				}
				buf.Write(cl)
			case <-timer.C:
				return buf.String()
			case <-ctx.Done():
				return buf.String()
			}
		}
	}

	readUntilPrompt := func(timeout time.Duration) (string, error) {
		var buf bytes.Buffer
		timer := time.NewTimer(timeout)
		defer timer.Stop()
		pRe := telPromptRe
		if osHint == "vpcs" {
			pRe = vpcsPromptRe
		}
		for {
			select {
			case chunk, ok := <-sub.Ch:
				if !ok {
					return buf.String(), nil
				}
				cl, rep := filterTelnetIAC(chunk)
				if len(rep) > 0 {
					_, _ = sub.Write(rep)
				}
				buf.Write(cl)
				cur := ansiCleanRe.ReplaceAllString(buf.String(), "")
				// Handle pager --More-- defensively
				if strings.Contains(cur, "--More--") {
					_, _ = sub.Write([]byte(" "))
					buf.Reset()
					buf.WriteString(strings.ReplaceAll(cur, "--More--", ""))
					continue
				}
				if strings.Contains(cur, "\n") && pRe.MatchString(cur) {
					return cur, nil
				}
			case <-timer.C:
				return buf.String(), errors.New("timeout waiting for console prompt")
			case <-ctx.Done():
				return buf.String(), ctx.Err()
			}
		}
	}

	// Drain initial banner & wake prompt gently with CR (never exit!)
	_ = drainAndReply(160 * time.Millisecond)
	_, _ = sub.Write([]byte("\r"))
	wake := drainAndReply(450 * time.Millisecond)
	inCfgMode := telCfgPromptRe.MatchString(wake)

	// Ensure privileged exec for IOS/NX-OS/EOS/ASAv if parked at user '>' prompt
	if (osHint == "ios" || osHint == "nxos" || osHint == "eos" || osHint == "asa") && !inCfgMode {
		trimmed := strings.TrimSpace(wake)
		if strings.HasSuffix(trimmed, ">") {
			_, _ = sub.Write([]byte("enable\r"))
			enOut := drainAndReply(450 * time.Millisecond)
			if strings.Contains(strings.ToLower(enOut), "password:") {
				_, _ = sub.Write([]byte("cisco\r"))
				_ = drainAndReply(450 * time.Millisecond)
			}
		}
	}

	if !configMode {
		switch osHint {
		case "ios", "nxos", "eos":
			pagerCmd := "terminal length 0"
			if inCfgMode {
				pagerCmd = "do " + pagerCmd
			}
			_, _ = sub.Write([]byte(pagerCmd + "\r"))
			_, _ = readUntilPrompt(2500 * time.Millisecond)
		case "asa":
			_, _ = sub.Write([]byte("terminal pager 0\r"))
			_, _ = readUntilPrompt(2500 * time.Millisecond)
		}
	}

	for _, cmd := range cmds {
		sendCmd := cmd
		if !configMode && inCfgMode && (osHint == "ios" || osHint == "nxos" || osHint == "eos") && strings.HasPrefix(strings.ToLower(cmd), "show ") {
			sendCmd = "do " + cmd
		}
		_, err := sub.Write([]byte(sendCmd + "\r"))
		if err != nil {
			return results, err
		}
		raw, rerr := readUntilPrompt(6 * time.Second)
		results[cmd] = cleanTelnetOutput(raw, sendCmd)
		if rerr != nil && results[cmd] == "" {
			return results, rerr
		}
	}
	return results, nil
}

func runPythonACLDecode(ctx context.Context, payload map[string]any) (map[string]any, error) {
	inBytes, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	cctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	cmd := exec.CommandContext(cctx, "python3", aclDecodeScriptPath, "--parse-tables")
	cmd.Stdin = bytes.NewReader(inBytes)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("pnet_acldecode failed: %w (%s)", err, strings.TrimSpace(stderr.String()))
	}
	var out map[string]any
	if err := json.Unmarshal(stdout.Bytes(), &out); err != nil {
		return nil, err
	}
	return out, nil
}

// --- POST /api/ext/device-tables ---

func (s *server) handleDeviceTables(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	var req struct {
		NodeID     string         `json:"node_id"`
		NodeName   string         `json:"node_name"`
		Tables     []string       `json:"tables"`
		PktFields  map[string]any `json:"pkt_fields"`
		ACLBefore  any            `json:"acl_before"`
		SyslogHits any            `json:"syslog_hits"`
		TapDropped bool           `json:"tap_dropped"`
	}
	if err := common.DecodeJSONBodyLimit(w, r, 512<<10, &req); err != nil && !errors.Is(err, io.EOF) {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	nodes, err := s.auth.FetchSessionNodes(r)
	if err != nil {
		common.WriteErr(w, http.StatusBadGateway, "failed to load session nodes")
		return
	}
	targetID := strings.TrimSpace(req.NodeID)
	var node auth.NodeSummary
	found := false
	if targetID != "" {
		if n, exists := nodes[targetID]; exists {
			node, found = n, true
		}
	}
	if !found && strings.TrimSpace(req.NodeName) != "" {
		want := strings.ToLower(strings.TrimSpace(req.NodeName))
		for id, n := range nodes {
			if strings.ToLower(strings.TrimSpace(n.Name)) == want {
				targetID, node, found = id, n, true
				break
			}
		}
	}
	if !found {
		common.WriteErr(w, http.StatusNotFound, "node not found in active lab session")
		return
	}

	osHint, supported := resolveOSHint(node.Template, node.Type)
	hostIPs := listHostIPv4s()
	if !supported {
		common.WriteOK(w, "wire-only device", map[string]any{
			"node_id":   targetID,
			"node_name": node.Name,
			"os_hint":   osHint,
			"supported": false,
			"read_at":   time.Now().Unix(),
			"routes":    []any{},
			"arp":       []any{},
			"nat":       []any{},
			"acls":      []any{},
			"acl_match": map[string]any{
				"confidence": "Wire-only",
				"reason":     "Device template does not expose a supported CLI table parser.",
			},
			"host_ips": hostIPs,
		})
		return
	}

	cmdMap := readOnlyTableCommands(osHint, req.Tables)
	cmdOrder := make([]string, 0, len(cmdMap))
	keyOrder := make([]string, 0, len(cmdMap))
	for _, k := range []string{"routes", "arp", "nat", "acl"} {
		if c, ok := cmdMap[k]; ok {
			keyOrder = append(keyOrder, k)
			cmdOrder = append(cmdOrder, c)
		}
	}
	if len(cmdOrder) == 0 {
		common.WriteErr(w, http.StatusBadRequest, "no supported tables requested")
		return
	}
	// Strict read-only guard before touching ConsoleMux
	for _, c := range cmdOrder {
		lc := strings.ToLower(strings.TrimSpace(c))
		if !strings.HasPrefix(lc, "show ") && !strings.HasPrefix(lc, "ip ") && !strings.HasPrefix(lc, "nft ") {
			common.WriteErr(w, http.StatusBadRequest, "refusing non-read-only command")
			return
		}
	}

	addr, err := s.resolveNodeConsoleAddr(r.Context(), sess, node, targetID)
	if err != nil {
		common.WriteErr(w, http.StatusConflict, err.Error())
		return
	}
	cctx, cancel := context.WithTimeout(r.Context(), 20*time.Second)
	defer cancel()
	rawByCmd, err := s.runConsoleBatchMux(cctx, addr, osHint, cmdOrder, false)
	if err != nil && len(rawByCmd) == 0 {
		common.WriteErr(w, http.StatusGatewayTimeout, "console read failed: "+err.Error())
		return
	}

	rawOut := make(map[string]string, len(keyOrder))
	for i, k := range keyOrder {
		rawOut[k] = rawByCmd[cmdOrder[i]]
	}

	// Automatically blend live ACL syslog hits if collector is active for this session
	syslogHits := req.SyslogHits
	if syslogHits == nil {
		aclSyslogMgr.mu.Lock()
		if aclSyslogMgr.sess != nil && aclSyslogMgr.sess.sessionID == sess.ID {
			aclSyslogMgr.sess.mu.Lock()
			cp := make([]aclSyslogHit, len(aclSyslogMgr.sess.hits))
			copy(cp, aclSyslogMgr.sess.hits)
			aclSyslogMgr.sess.mu.Unlock()
			if len(cp) > 0 {
				syslogHits = cp
			}
		}
		aclSyslogMgr.mu.Unlock()
	}

	pyPayload := map[string]any{
		"node":        node.Name,
		"os_hint":     osHint,
		"raw_routes":  rawOut["routes"],
		"raw_arp":     rawOut["arp"],
		"raw_nat":     rawOut["nat"],
		"raw_acl":     rawOut["acl"],
		"pkt_fields":  req.PktFields,
		"acl_before":  req.ACLBefore,
		"syslog_hits": syslogHits,
		"tap_dropped": req.TapDropped,
	}
	parsed, perr := runPythonACLDecode(cctx, pyPayload)
	if perr != nil {
		common.WriteErr(w, http.StatusInternalServerError, perr.Error())
		return
	}
	parsed["node_id"] = targetID
	parsed["node_name"] = node.Name
	parsed["os_hint"] = osHint
	parsed["supported"] = true
	parsed["read_at"] = time.Now().Unix()
	parsed["raw"] = rawOut
	parsed["host_ips"] = hostIPs
	common.WriteOK(w, "device tables read", parsed)
}

// --- Decision 2B: Ephemeral Opt-In ACL Syslog Collector (+ Unchecked-by-default Temp Push & Auto-Revert) ---

func (s *aclSyslogSession) stop(srv *server) {
	s.mu.Lock()
	if s.stopDone == nil {
		s.stopDone = make(chan struct{})
	}
	done := s.stopDone
	s.mu.Unlock()

	s.stopOnce.Do(func() {
		defer close(done)
		s.mu.Lock()
		if !s.active {
			s.mu.Unlock()
			return
		}
		s.active = false
		cancel := s.cancel
		conn := s.conn
		pushed := append([]pushedNodeRevert(nil), s.pushed...)
		s.pushed = nil
		s.mu.Unlock()

		if cancel != nil {
			cancel()
		}
		if conn != nil {
			_ = conn.Close()
		}
		s.wg.Wait()

		revertedNames := make([]string, 0, len(pushed))
		for _, pn := range pushed {
			revertedNames = append(revertedNames, pn.NodeName)
		}

		var warns []string
		if srv != nil && len(pushed) > 0 {
			for _, pn := range pushed {
				if !ipv4SimpleRe.MatchString(pn.HostIP) {
					warns = append(warns, fmt.Sprintf("%s: invalid host IP skipped on revert", pn.NodeName))
					continue
				}
				rctx, rcancel := context.WithTimeout(context.Background(), 12*time.Second)
				hostLine := iosLoggingHostLine(pn.HostIP, pn.Port)
				var cmds []string
				cmds = append(cmds, "configure terminal")
				if !pn.HadHostLine {
					cmds = append(cmds, "no "+hostLine)
				}
				if !pn.HadTrapLine {
					cmds = append(cmds, "no logging trap")
				} else if pn.OrigTrapLine != "" {
					cmds = append(cmds, pn.OrigTrapLine)
				}
				cmds = append(cmds, "end")
				_, err := srv.runConsoleBatchMux(rctx, pn.Addr, pn.OSHint, cmds, true)
				if err != nil {
					warns = append(warns, fmt.Sprintf("%s: auto-revert failed (%v) — verify running-config manually", pn.NodeName, err))
				} else {
					// Confirm running-config no longer has the temporary logging host (when we added it)
					if !pn.HadHostLine {
						vRes, verr := srv.runConsoleBatchMux(rctx, pn.Addr, pn.OSHint, []string{"show running-config | include ^logging host " + pn.HostIP}, false)
						if verr == nil {
							for _, v := range vRes {
								if strings.Contains(v, hostLine) {
									warns = append(warns, fmt.Sprintf("%s: %s still present in running-config", pn.NodeName, hostLine))
								}
							}
						}
					}
				}
				rcancel()
			}
		}
		s.mu.Lock()
		s.revertedNodes = revertedNames
		s.revertWarns = warns
		s.mu.Unlock()
	})
	<-done
}

func (s *server) handleACLSyslogStart(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	u, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	var req struct {
		BridgeIP    string   `json:"bridge_ip"`
		MaxSec      int      `json:"max_sec"`
		PushConfig  bool     `json:"push_config"`   // unchecked-by-default Decision 2B
		PushNodeIDs []string `json:"push_node_ids"` // only used if PushConfig == true
		ACLName     string   `json:"acl_name"`
	}
	if err := common.DecodeJSONBodyLimit(w, r, 16<<10, &req); err != nil && !errors.Is(err, io.EOF) {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	if req.ACLName != "" && !aclNameSafeRe.MatchString(req.ACLName) {
		common.WriteErr(w, http.StatusBadRequest, "invalid acl_name")
		return
	}
	if req.PushConfig {
		// Require lab edit permission & unlocked lab to temporarily touch running-config
		if !s.auth.CanEditSession(r, u) || sess.Lock != 0 {
			common.WriteErr(w, http.StatusForbidden, "lab edit permission required for temporary logging push")
			return
		}
	}

	maxSec := req.MaxSec
	if maxSec <= 0 || maxSec > aclSyslogMaxSec {
		maxSec = aclSyslogMaxSec
	}
	hostIPs := listHostIPv4s()
	bridgeIP := strings.TrimSpace(req.BridgeIP)
	if bridgeIP == "" && len(hostIPs) > 0 {
		bridgeIP = hostIPs[0]
	}
	if bridgeIP != "" && !ipv4SimpleRe.MatchString(bridgeIP) {
		common.WriteErr(w, http.StatusBadRequest, "invalid bridge_ip")
		return
	}

	// Stop any prior ephemeral listener cleanly (and revert any pushed nodes first!)
	aclSyslogMgr.closeAll(s)

	// Bind UDP 514 when free, otherwise ephemeral high port
	port := 514
	conn, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4zero, Port: 514})
	if err != nil {
		conn, err = net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4zero, Port: 0})
		if err != nil {
			common.WriteErr(w, http.StatusInternalServerError, "failed to bind UDP syslog socket: "+err.Error())
			return
		}
		port = conn.LocalAddr().(*net.UDPAddr).Port
	}

	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(maxSec)*time.Second)
	now := time.Now()
	ss := &aclSyslogSession{
		stopDone:  make(chan struct{}),
		active:    true,
		sessionID: sess.ID,
		port:      port,
		hostIPs:   hostIPs,
		bridgeIP:  bridgeIP,
		startedAt: now,
		expiresAt: now.Add(time.Duration(maxSec) * time.Second),
		conn:      conn,
		cancel:    cancel,
		lines:     make([]aclSyslogLine, 0, 64),
		hits:      make([]aclSyslogHit, 0, 64),
	}

	ss.wg.Add(1)
	go func(sRef *aclSyslogSession, gctx context.Context) {
		defer sRef.wg.Done()
		buf := make([]byte, 4096)
		for {
			_ = sRef.conn.SetReadDeadline(time.Now().Add(250 * time.Millisecond))
			n, raddr, rerr := sRef.conn.ReadFromUDP(buf)
			if rerr != nil {
				if gctx.Err() != nil {
					break
				}
				if ne, ok := rerr.(net.Error); ok && ne.Timeout() {
					continue
				}
				break
			}
			line := strings.TrimSpace(string(buf[:n]))
			if line == "" {
				continue
			}
			from := ""
			if raddr != nil {
				from = raddr.IP.String()
			}
			ts := time.Now().Unix()
			hit := parseSyslogHit(from, ts, line)
			sRef.mu.Lock()
			if len(sRef.lines) >= aclSyslogMaxLines {
				sRef.truncated = true
			} else {
				sRef.lines = append(sRef.lines, aclSyslogLine{Seq: sRef.nextSeq, Ts: ts, From: from, Raw: line})
				sRef.nextSeq++
			}
			if hit != nil && len(sRef.hits) < aclSyslogMaxLines {
				sRef.hits = append(sRef.hits, *hit)
			}
			sRef.mu.Unlock()
		}
	}(ss, ctx)

	// Watch context expiry so UDP socket closes and pushed running-config auto-reverts automatically!
	go func(sRef *aclSyslogSession, gctx context.Context, srv *server) {
		<-gctx.Done()
		sRef.stop(srv)
	}(ss, ctx, s)

	var pushedNames []string
	var pushErrors []string
	if req.PushConfig && len(req.PushNodeIDs) > 0 && bridgeIP != "" {
		nodes, nerr := s.auth.FetchSessionNodes(r)
		if nerr == nil {
			for _, nid := range req.PushNodeIDs {
				nid = strings.TrimSpace(nid)
				node, exists := nodes[nid]
				if !exists {
					continue
				}
				osHint, supported := resolveOSHint(node.Template, node.Type)
				if !supported || osHint != "ios" {
					pushErrors = append(pushErrors, node.Name+": temporary push supports IOS/vIOS/IOL/IOS-XE only")
					continue
				}
				addr, aerr := s.resolveNodeConsoleAddr(r.Context(), sess, node, nid)
				if aerr != nil {
					pushErrors = append(pushErrors, node.Name+": "+aerr.Error())
					continue
				}
				pctx, pcancel := context.WithTimeout(r.Context(), 12*time.Second)
				chk, cerr := s.runConsoleBatchMux(pctx, addr, osHint, []string{"show running-config | include ^logging "}, false)
				if cerr != nil {
					pcancel()
					pushErrors = append(pushErrors, node.Name+": failed to read current logging config")
					continue
				}
				origRaw := ""
				for _, v := range chk {
					origRaw += v + "\n"
				}
				hostLine := iosLoggingHostLine(bridgeIP, port)
				hadHost := strings.Contains(origRaw, hostLine)
				hadTrap := false
				origTrap := ""
				for _, ln := range strings.Split(origRaw, "\n") {
					tl := strings.TrimSpace(ln)
					if strings.HasPrefix(tl, "logging trap ") {
						hadTrap = true
						origTrap = tl
					}
				}
				// Push ONLY to running-config — NEVER write memory!
				var pushCmds []string
				pushCmds = append(pushCmds, "configure terminal")
				if !hadHost {
					pushCmds = append(pushCmds, hostLine)
				}
				if !hadTrap {
					pushCmds = append(pushCmds, "logging trap informational")
				}
				pushCmds = append(pushCmds, "end")
				if len(pushCmds) > 2 {
					_, perr := s.runConsoleBatchMux(pctx, addr, osHint, pushCmds, true)
					pcancel()
					if perr != nil {
						pushErrors = append(pushErrors, node.Name+": push failed ("+perr.Error()+")")
						continue
					}
				} else {
					pcancel()
				}
				ss.mu.Lock()
				ss.pushed = append(ss.pushed, pushedNodeRevert{
					NodeID: nid, NodeName: node.Name, Addr: addr, OSHint: osHint,
					HostIP: bridgeIP, Port: port, HadHostLine: hadHost, HadTrapLine: hadTrap, OrigTrapLine: origTrap,
				})
				ss.mu.Unlock()
				pushedNames = append(pushedNames, node.Name)
			}
		}
	}

	aclSyslogMgr.mu.Lock()
	aclSyslogMgr.sess = ss
	aclSyslogMgr.mu.Unlock()

	snippet := fmt.Sprintf("conf t\n logging host %s\n logging trap informational\nend", bridgeIP)
	if port != 514 {
		snippet = fmt.Sprintf("conf t\n logging host %s transport udp port %d\n logging trap informational\nend", bridgeIP, port)
	}
	common.WriteOK(w, "acl syslog listener started", map[string]any{
		"active":            true,
		"port":              port,
		"host_ips":          hostIPs,
		"bridge_ip":         bridgeIP,
		"max_sec":           maxSec,
		"suggested_snippet": snippet,
		"pushed_nodes":      pushedNames,
		"push_errors":       pushErrors,
	})
}

func (s *server) handleACLSyslogStop(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	if _, _, ok := s.requireUnlockedLabEdit(w, r, true); !ok {
		return
	}
	aclSyslogMgr.mu.Lock()
	ss := aclSyslogMgr.sess
	aclSyslogMgr.sess = nil
	aclSyslogMgr.mu.Unlock()
	if ss == nil {
		common.WriteOK(w, "acl syslog listener already stopped", map[string]any{
			"active": false, "line_count": 0, "hit_count": 0, "hits": []any{}, "revert_warnings": []string{},
		})
		return
	}
	ss.stop(s)
	ss.mu.Lock()
	out := map[string]any{
		"active":          false,
		"port":            ss.port,
		"line_count":      len(ss.lines),
		"hit_count":       len(ss.hits),
		"truncated":       ss.truncated,
		"hits":            ss.hits,
		"reverted_nodes":  ss.revertedNodes,
		"revert_warnings": ss.revertWarns,
	}
	ss.mu.Unlock()
	common.WriteOK(w, "acl syslog listener stopped", out)
}

func (s *server) handleACLSyslogEvents(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		common.WriteErr(w, http.StatusMethodNotAllowed, "GET required")
		return
	}
	if _, _, ok := s.requireUnlockedLabEdit(w, r, true); !ok {
		return
	}
	aclSyslogMgr.mu.Lock()
	ss := aclSyslogMgr.sess
	aclSyslogMgr.mu.Unlock()
	if ss == nil {
		common.WriteOK(w, "no active acl syslog listener", map[string]any{
			"active": false, "line_count": 0, "hit_count": 0, "lines": []any{}, "hits": []any{}, "host_ips": listHostIPv4s(),
		})
		return
	}
	ss.mu.Lock()
	out := map[string]any{
		"active":          ss.active,
		"port":            ss.port,
		"bridge_ip":       ss.bridgeIP,
		"host_ips":        ss.hostIPs,
		"line_count":      len(ss.lines),
		"hit_count":       len(ss.hits),
		"truncated":       ss.truncated,
		"lines":           ss.lines,
		"hits":            ss.hits,
		"revert_warnings": ss.revertWarns,
	}
	ss.mu.Unlock()
	common.WriteOK(w, "acl syslog events", out)
}
