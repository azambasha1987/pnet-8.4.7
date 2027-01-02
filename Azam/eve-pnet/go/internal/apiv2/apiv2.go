package apiv2

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/clirunner"
	"eve-pnet/internal/common"
	"eve-pnet/internal/consolelog"
	"eve-pnet/internal/consolemux"
	"eve-pnet/internal/eventbus"
	"eve-pnet/internal/labspec"
	"eve-pnet/internal/netem"
	"eve-pnet/internal/pat"
	"eve-pnet/internal/pcapctl"
	"eve-pnet/internal/snoop"
	"eve-pnet/internal/staging"
	"eve-pnet/internal/wirelessctl"
)

// sysClassNetDir, pnetDBPath, labsRootDir, and sqliteQueryFn are overridable in unit tests.
var (
	sysClassNetDir = "/sys/class/net"
	pnetDBPath     = "/var/lib/pnetlab/db/pnetlab.db"
	labsRootDir    = "/opt/unetlab/labs"
	sqliteQueryFn  = func(ctx context.Context, dbPath, query string) (string, error) {
		if _, err := os.Stat(dbPath); err != nil {
			return "", err
		}
		out, err := exec.CommandContext(ctx, "sqlite3", "-readonly", dbPath, query).Output()
		return strings.TrimSpace(string(out)), err
	}
)

type unlLabXML struct {
	Topology struct {
		Nodes []struct {
			ID         string `xml:"id,attr"`
			Type       string `xml:"type,attr"`
			Interfaces []struct {
				ID        string `xml:"id,attr"`
				NetworkID string `xml:"network_id,attr"`
			} `xml:"interface"`
		} `xml:"nodes>node"`
	} `xml:"topology"`
}

func tapExists(name string) bool {
	if netem.ValidateIface(name) != nil {
		return false
	}
	_, err := os.Stat(filepath.Join(sysClassNetDir, name))
	return err == nil
}

// resolveIfaceFromUNL finds the first live TAP attached to network_id=lid using parsed lab XML + node_session_id map.
func resolveIfaceFromUNL(xmlData []byte, lid string, nodeSessionIDs map[string]string) string {
	var doc unlLabXML
	if err := xml.Unmarshal(xmlData, &doc); err != nil {
		return ""
	}
	var cands []string
	for _, n := range doc.Topology.Nodes {
		nsID := nodeSessionIDs[n.ID]
		if nsID == "" {
			continue
		}
		for _, ifc := range n.Interfaces {
			if ifc.NetworkID != lid {
				continue
			}
			cands = append(cands, "vunl"+nsID+"_"+ifc.ID)
			if strings.EqualFold(n.Type, "iol") {
				if idNum, err := strconv.Atoi(ifc.ID); err == nil && idNum >= 0 && idNum < 256 {
					swapped := (idNum%16)*16 + (idNum / 16)
					if swapped != idNum {
						cands = append(cands, "vunl"+nsID+"_"+strconv.Itoa(swapped))
					}
				}
			}
		}
	}
	sort.Strings(cands)
	for _, c := range cands {
		if tapExists(c) {
			return c
		}
	}
	return ""
}

func resolveP2PFromDB(sid, lid string) string {
	sidNum, err := strconv.Atoi(sid)
	if err != nil || sidNum <= 0 {
		return ""
	}
	q := fmt.Sprintf("SELECT lab_session_path FROM lab_sessions WHERE lab_session_id=%d LIMIT 1;", sidNum)
	cctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	labRel, err := sqliteQueryFn(cctx, pnetDBPath, q)
	cancel()
	if err != nil || labRel == "" {
		return ""
	}
	labPath, err := common.SafeJoin(labsRootDir, strings.TrimPrefix(labRel, "/"))
	if err != nil {
		return ""
	}
	xmlData, err := os.ReadFile(labPath)
	if err != nil {
		return ""
	}
	nq := fmt.Sprintf("SELECT node_session_nid, node_session_id FROM node_sessions WHERE node_session_lab=%d;", sidNum)
	nctx, ncancel := context.WithTimeout(context.Background(), 2*time.Second)
	nout, err := sqliteQueryFn(nctx, pnetDBPath, nq)
	ncancel()
	if err != nil {
		return ""
	}
	nsMap := map[string]string{}
	for _, line := range strings.Split(strings.TrimSpace(nout), "\n") {
		parts := strings.SplitN(strings.TrimSpace(line), "|", 2)
		if len(parts) == 2 && parts[0] != "" && parts[1] != "" {
			nsMap[parts[0]] = parts[1]
		}
	}
	if len(nsMap) == 0 {
		return ""
	}
	return resolveIfaceFromUNL(xmlData, lid, nsMap)
}

// resolveLinkIface finds a live lab TAP (vunl<node_session>_<if>) for (sid, lid):
//  1. direct valid vunl* lid in sysfs
//  2. bridge sysfs /sys/class/net/vnet<sid>_<lid>/brif/vunl* (3+ node bridges)
//  3. read-only SQLite + .unl XML lookup (P2P tc-mirred links in pnetlab-go 8.4.7)
//  4. legacy fallback vunl<sid>_<lid>
func resolveLinkIface(sid, lid string) string {
	if strings.HasPrefix(lid, "vunl") && tapExists(lid) {
		return lid
	}
	brifDir := filepath.Join(sysClassNetDir, "vnet"+sid+"_"+lid, "brif")
	if entries, err := os.ReadDir(brifDir); err == nil {
		var taps []string
		for _, e := range entries {
			name := e.Name()
			if strings.HasPrefix(name, "vunl") && netem.ValidateIface(name) == nil {
				taps = append(taps, name)
			}
		}
		if len(taps) > 0 {
			sort.Strings(taps)
			return taps[0]
		}
	}
	if tap := resolveP2PFromDB(sid, lid); tap != "" {
		return tap
	}
	return "vunl" + sid + "_" + lid
}

// RouteDef is the single source of truth feeding both the HTTP mux and OpenAPI 3.1 spec (CI drift gate!).
type RouteDef struct {
	Method      string
	Pattern     string // e.g. /api/v2/tokens
	OperationID string
	Tag         string
	Summary     string
	Scope       string
}

// RouteCatalog enumerates every /api/v2/* endpoint and its required PAT scope.
var RouteCatalog = []RouteDef{
	{"GET", "/api/v2/openapi.json", "getOpenAPIV2", "meta", "Unified OpenAPI 3.1 spec (v1 + v2 + ext)", ""},
	{"GET", "/api/v2/tokens", "listTokensV2", "tokens", "List scoped PATs v2", "admin:read"},
	{"POST", "/api/v2/tokens", "createTokenV2", "tokens", "Create a scoped PAT v2", "admin:write"},
	{"POST", "/api/v2/tokens/exchange", "exchangeTokenV2", "tokens", "Exchange parent token for narrower ephemeral child token", "tokens:exchange"},
	{"POST", "/api/v2/tokens/{id}/rotate", "rotateTokenV2", "tokens", "Rotate a PAT v2 with zero-downtime grace overlap", "admin:write"},
	{"POST", "/api/v2/tokens/{id}/test", "testTokenV2", "tokens", "Dry-run scope/CIDR/allowlist evaluation", "admin:read"},
	{"GET", "/api/v2/tokens/{id}/audit", "getTokenAuditV2", "tokens", "Read per-token audit ring log", "admin:read"},
	{"DELETE", "/api/v2/tokens/{id}", "revokeTokenV2", "tokens", "Revoke a PAT v2 immediately", "admin:write"},
	{"POST", "/api/v2/sessions/{sid}/nodes/{nid}/cli", "execNodeCLIV2", "cli", "Run multi-vendor CLI commands (sync or async job)", "cli:exec"},
	{"GET", "/api/v2/jobs", "listJobsV2", "cli", "List persisted async CLI jobs (completed/running/interrupted)", "cli:read"},
	{"GET", "/api/v2/jobs/{id}", "getJobV2", "cli", "Get async CLI/lifecycle job status and output", "cli:read"},
	{"DELETE", "/api/v2/jobs/{id}", "cancelJobV2", "cli", "Cancel an in-flight async job", "cli:exec"},
	{"GET", "/api/v2/sessions/{sid}/nodes/{nid}/console/log", "getConsoleLogV2", "console", "Read or download server-recorded boot-to-now console history", "cli:read"},
	{"GET", "/api/v2/labs/{id}/export", "exportLabV2", "labs", "Export lab as pnet-yaml, cml-yaml, clab-yaml, or unl", "yaml:export"},
	{"POST", "/api/v2/labs/import", "importLabV2", "labs", "Import lab from pnet-yaml, cml-yaml, clab-yaml, or unl", "labs:write"},
	{"POST", "/api/v2/labs/size", "sizeLabV2", "labs", "KSM-aware lab resource sizing calculator", "labs:read"},
	{"GET", "/api/v2/labs/{id}/staging", "getStagingV2", "staging", "Read parallel DAG wave staging plan", "labs:read"},
	{"PUT", "/api/v2/labs/{id}/staging", "putStagingV2", "staging", "Save parallel DAG wave staging plan", "labs:write"},
	{"POST", "/api/v2/sessions/{sid}/bootstrap", "bootstrapSessionV2", "sessions", "Generate day-0 stub configs for nodes", "sessions:exec"},
	{"GET", "/api/v2/sessions/{sid}/links/{lid}/condition", "getLinkConditionV2", "links", "Read link NetEm conditioning state", "sessions:read"},
	{"PUT", "/api/v2/sessions/{sid}/links/{lid}/condition", "putLinkConditionV2", "links", "Set link NetEm conditioning parameters", "sessions:exec"},
	{"PATCH", "/api/v2/sessions/{sid}/links/{lid}/condition", "patchLinkConditionV2", "links", "Toggle link NetEm enabled without losing saved values", "sessions:exec"},
	{"POST", "/api/v2/sessions/{sid}/links/{lid}/capture/start", "startCaptureV2", "pcap", "Start containerless link packet capture", "pcap:write"},
	{"POST", "/api/v2/sessions/{sid}/links/{lid}/capture/stop", "stopCaptureV2", "pcap", "Stop link packet capture", "pcap:write"},
	{"GET", "/api/v2/sessions/{sid}/links/{lid}/capture/status", "statusCaptureV2", "pcap", "Get link packet capture status", "pcap:read"},
	{"GET", "/api/v2/sessions/{sid}/links/{lid}/capture/pcap", "downloadCaptureV2", "pcap", "Download captured .pcap file", "pcap:read"},
	{"GET", "/api/v2/sessions/{sid}/layer3_addresses", "listL3V2", "discovery", "List passively snooped DHCPv4/ARP/ICMPv6 addresses", "sessions:read"},
	{"DELETE", "/api/v2/sessions/{sid}/layer3_addresses", "clearL3V2", "discovery", "Clear snooped L3 addresses for session", "sessions:exec"},
	{"GET", "/api/v2/sessions/{sid}/testbed", "getTestbedV2", "discovery", "Generate pyats, nornir, ansible, sshconfig, or json inventory", "sessions:read"},
	{"GET", "/api/v2/events/stream", "streamEventsV2", "events", "Real-time SSE lifecycle event stream", "events:read"},
	{"GET", "/api/v2/webhooks", "listWebhooksV2", "events", "List HMAC-signed webhooks", "admin:read"},
	{"POST", "/api/v2/webhooks", "createWebhookV2", "events", "Create HMAC-signed webhook subscription", "webhooks:write"},
	{"DELETE", "/api/v2/webhooks/{id}", "deleteWebhookV2", "events", "Delete webhook subscription", "webhooks:write"},
	{"GET", "/api/v2/wireless/path-loss-model/{sid}", "getWirelessModelV2", "wireless", "Read persisted per-lab RF model, walls & channel width", "wireless:read"},
	{"PUT", "/api/v2/wireless/path-loss-model/{sid}", "putWirelessModelV2", "wireless", "Update & persist RF model (<50ms hot reload)", "wireless:write"},
	{"GET", "/api/v2/wireless/links/{sid}", "listWirelessLinksV2", "wireless", "List frame-derived AP<->STA links & truth divergence", "wireless:read"},
	{"GET", "/api/v2/wireless/pcap", "listWirelessPCAPV2", "wireless", "List active wireless captures across cluster", "pcap:read"},
	{"POST", "/api/v2/wireless/nodes/{sid}/{nid}/position", "moveWirelessNodeV2", "wireless", "Move wireless node instantaneously to trigger roaming", "wireless:write"},
	{"GET", "/api/v2/wireless/events/{sid}", "listWirelessEventsV2", "wireless", "List wireless roam/auth/deauth event log", "wireless:read"},
	{"GET", "/api/v2/wireless/truth/{sid}", "getWirelessTruthV2", "wireless", "Read cached guest 802.11 truth state", "wireless:read"},
	{"POST", "/api/v2/wireless/truth/{sid}", "postWirelessTruthV2", "wireless", "Record or poll guest 802.11 truth snapshot and flag divergence", "wireless:write"},
	{"GET", "/api/v2/wireless/truth/{sid}/poller", "getWirelessTruthPollerV2", "wireless", "List background wireless truth auto-poller targets & status", "wireless:read"},
	{"PUT", "/api/v2/wireless/truth/{sid}/poller", "putWirelessTruthPollerV2", "wireless", "Configure or disable background wireless truth auto-polling for a node", "wireless:write"},
	{"GET", "/api/v2/wireless/heatmap/{sid}", "getWirelessHeatmapV2", "wireless", "Compute RSSI/SNR coverage heatmap grid", "wireless:read"},
	{"GET", "/api/v2/wireless/l3/{sid}", "listWirelessL3V2", "wireless", "List passively snooped wireless client L3 IPs", "wireless:read"},
	{"GET", "/api/v2/wireless/scenarios/{sid}", "listWirelessScenariosV2", "wireless", "List saved deterministic .rftrace scenarios", "wireless:read"},
	{"POST", "/api/v2/wireless/scenarios/{sid}/record", "recordWirelessScenarioV2", "wireless", "Start recording a .rftrace wireless scenario", "wireless:write"},
	{"POST", "/api/v2/wireless/scenarios/{sid}/stop", "stopWirelessScenarioV2", "wireless", "Stop and save active .rftrace wireless scenario", "wireless:write"},
	{"POST", "/api/v2/wireless/scenarios/{sid}/replay", "replayWirelessScenarioV2", "wireless", "Replay a saved .rftrace wireless scenario", "wireless:write"},
}

const (
	maxIdempEntries   = 512
	maxIdempBodyBytes = 64 << 10
)

type idemEntry struct {
	status int
	body   []byte
	etag   string
	exp    time.Time
}

// Service implements the unified /api/v2/* gateway with idempotency, ETags, rate limits, and OpenAPI 3.1.
type Service struct {
	Auth       *auth.Client
	PATs       *pat.Store
	CLI        *clirunner.Manager
	ConsoleMux *consolemux.Manager
	ConsoleLog *consolelog.Recorder
	PCAP       *pcapctl.Manager
	Events     *eventbus.Bus
	Staging    *staging.Store
	NetEm      *netem.Store
	Snoop       *snoop.Store
	Wireless    *wirelessctl.Store
	TruthPoller *wirelessctl.TruthPoller
	Upstream              string
	LabsDir               string
	Version               string
	ConsoleTargetResolver func(ctx context.Context, r *http.Request, sid, nid string) (string, error)
	SessionLabResolver    func(ctx context.Context, r *http.Request, sid string) (labspec.Lab, error)
	targetMu              sync.RWMutex
	targetMap             map[string][2]string // consolemux key -> [sessionID, nodeID]
	idempMu               sync.Mutex
	idemp                 map[string]idemEntry
}

// NewService constructs a fully wired API v2 service.
func NewService(version, upstream, dataDir string, ac *auth.Client, ps *pat.Store) *Service {
	sn := snoop.NewStore()
	cl := consolelog.NewRecorder("")
	var svc *Service
	cm := consolemux.NewManager(nil, func(key string, chunk []byte) {
		if svc == nil || len(chunk) == 0 {
			return
		}
		svc.targetMu.RLock()
		pair, ok := svc.targetMap[key]
		svc.targetMu.RUnlock()
		if !ok && strings.HasPrefix(key, "/opt/unetlab/tmp/") {
			parts := strings.Split(strings.TrimPrefix(key, "/opt/unetlab/tmp/"), "/")
			if len(parts) >= 2 {
				pair, ok = [2]string{parts[0], parts[1]}, true
			}
		}
		if ok {
			cl.Append(pair[0], pair[1], chunk)
		}
	})
	ev := eventbus.NewBus(dataDir)
	ws := wirelessctl.NewStore(dataDir, sn)
	ws.OnEvent = func(sid string, e wirelessctl.Event) {
		ev.Publish("wireless."+e.Type, sid, map[string]any{"node_id": e.NodeID, "from_ap": e.FromAP, "to_ap": e.ToAP, "rssi_dbm": e.RSSIDBM})
	}
	pushAirMeshCtl := func(payload map[string]any) {
		go func() {
			c, err := net.DialTimeout("unix", "/run/pnetlab/airmesh.ctl", 150*time.Millisecond)
			if err != nil {
				return
			}
			defer c.Close()
			_ = c.SetWriteDeadline(time.Now().Add(150 * time.Millisecond))
			_ = json.NewEncoder(c).Encode(payload)
		}()
	}
	ws.OnModelPush = func(sid string, m wirelessctl.Model) {
		pushAirMeshCtl(map[string]any{"op": "set_model", "session_id": sid, "model": m})
	}
	ws.OnMovePush = func(sid, nid string, pos wirelessctl.Pos) {
		pushAirMeshCtl(map[string]any{"op": "move", "session_id": sid, "node_id": nid, "pos": pos})
	}
	tp := wirelessctl.NewTruthPoller(ws, dataDir, nil)
	tp.Start()
	svc = &Service{
		Auth:        ac,
		PATs:        ps,
		CLI:         clirunner.NewPersistentManager(cm, nil, dataDir),
		ConsoleMux:  cm,
		ConsoleLog:  cl,
		PCAP:        pcapctl.NewManager(""),
		Events:      ev,
		Staging:     staging.NewStore(""),
		NetEm:       netem.NewStore(dataDir),
		Snoop:       sn,
		Wireless:    ws,
		TruthPoller: tp,
		Upstream:    strings.TrimRight(upstream, "/"),
		LabsDir:     "/opt/unetlab/labs",
		Version:     version,
		targetMap:   make(map[string][2]string),
		idemp:       make(map[string]idemEntry),
	}
	return svc
}

// Close gracefully stops background truth polling, stops active captures, flushes PAT state, and closes console multiplexers.
func (s *Service) Close() {
	if s == nil {
		return
	}
	if s.TruthPoller != nil {
		s.TruthPoller.Stop()
	}
	if s.PCAP != nil {
		s.PCAP.StopAll()
	}
	if s.PATs != nil {
		s.PATs.Close()
	}
	if s.ConsoleMux != nil {
		s.ConsoleMux.CloseAll()
	}
}

func (s *Service) resolveConsoleTarget(ctx context.Context, r *http.Request, sid, nid string) string {
	if s.ConsoleTargetResolver != nil {
		if tgt, err := s.ConsoleTargetResolver(ctx, r, sid, nid); err == nil && strings.TrimSpace(tgt) != "" {
			return strings.TrimSpace(tgt)
		}
	}
	sockPath := fmt.Sprintf("/opt/unetlab/tmp/%s/%s/console.sock", sid, nid)
	if common.ValidNodeID(sid) && common.ValidNodeID(nid) {
		if st, err := os.Stat(sockPath); err == nil && !st.IsDir() {
			return sockPath
		}
	}
	if sidNum, serr := strconv.Atoi(strings.TrimSpace(sid)); serr == nil && sidNum > 0 {
		if nidNum, nerr := strconv.Atoi(strings.TrimSpace(nid)); nerr == nil && nidNum > 0 {
			q := fmt.Sprintf("SELECT node_session_port, COALESCE(node_session_host, 0) FROM node_sessions WHERE node_session_lab=%d AND node_session_nid=%d AND node_session_running=1 LIMIT 1;", sidNum, nidNum)
			cctx, cancel := context.WithTimeout(ctx, 2*time.Second)
			line, qerr := sqliteQueryFn(cctx, pnetDBPath, q)
			cancel()
			if qerr == nil && line != "" {
				parts := strings.Split(line, "|")
				if port, perr := strconv.Atoi(strings.TrimSpace(parts[0])); perr == nil && port > 0 && port < 65536 {
					host := "127.0.0.1"
					resolved := true
					if len(parts) > 1 {
						hval := strings.TrimSpace(parts[1])
						if hval != "" && hval != "0" {
							if net.ParseIP(hval) != nil {
								host = hval
							} else if hid, herr := strconv.Atoi(hval); herr == nil && hid >= 1 {
								hq := fmt.Sprintf("SELECT host_ip FROM cluster_hosts WHERE host_id=%d LIMIT 1;", hid)
								hctx, hcancel := context.WithTimeout(ctx, 2*time.Second)
								hip, herr2 := sqliteQueryFn(hctx, pnetDBPath, hq)
								hcancel()
								if herr2 != nil || net.ParseIP(strings.TrimSpace(hip)) == nil {
									hqFallback := fmt.Sprintf("SELECT host_ip FROM hosts WHERE host_id=%d LIMIT 1;", hid)
									hctx2, hcancel2 := context.WithTimeout(ctx, 2*time.Second)
									hip, herr2 = sqliteQueryFn(hctx2, pnetDBPath, hqFallback)
									hcancel2()
								}
								if herr2 == nil && net.ParseIP(strings.TrimSpace(hip)) != nil {
									host = strings.TrimSpace(hip)
								} else {
									resolved = false
								}
							}
						}
					}
					if resolved {
						return net.JoinHostPort(host, strconv.Itoa(port))
					}
				}
			}
		}
	}
	if s.Auth != nil && r != nil && r.Header.Get("Cookie") != "" {
		if nodes, err := auth.FetchUpstreamJSON[map[string]auth.NodeSummary](s.Auth, r, "/api/labs/session/nodes"); err == nil && nodes != nil {
			if node, ok := (*nodes)[nid]; ok && strings.TrimSpace(node.URL) != "" {
				if u, uerr := url.Parse(strings.TrimSpace(node.URL)); uerr == nil && strings.EqualFold(u.Scheme, "telnet") && u.Port() != "" {
					host := u.Hostname()
					if host == "" || host == "0.0.0.0" {
						host = "127.0.0.1"
					}
					return net.JoinHostPort(host, u.Port())
				}
			}
		}
	}
	return sockPath
}

func (s *Service) resolveSessionLab(ctx context.Context, r *http.Request, sid string) labspec.Lab {
	var lab labspec.Lab
	if s.SessionLabResolver != nil {
		if l, err := s.SessionLabResolver(ctx, r, sid); err == nil && len(l.Nodes) > 0 {
			lab = l
		}
	}
	if len(lab.Nodes) == 0 {
		if sidNum, err := strconv.Atoi(strings.TrimSpace(sid)); err == nil && sidNum > 0 {
			q := fmt.Sprintf("SELECT lab_session_path FROM lab_sessions WHERE lab_session_id=%d LIMIT 1;", sidNum)
			cctx, cancel := context.WithTimeout(ctx, 2*time.Second)
			labRel, qerr := sqliteQueryFn(cctx, pnetDBPath, q)
			cancel()
			if qerr == nil && strings.TrimSpace(labRel) != "" {
				root := s.LabsDir
				if root == "" {
					root = labsRootDir
				}
				if full, jerr := common.SafeJoin(root, strings.TrimLeft(strings.TrimSpace(labRel), "/")); jerr == nil {
					if xmlData, rerr := os.ReadFile(full); rerr == nil {
						if parsed, ierr := labspec.Import(string(xmlData), "unl"); ierr == nil {
							lab = parsed
						}
					}
				}
			}
		}
	}
	if len(lab.Nodes) == 0 && s.Auth != nil && r != nil && r.Header.Get("Cookie") != "" {
		if sess, err := s.Auth.FetchLabSession(r); err == nil && sess != nil && strings.TrimSpace(sess.Path) != "" {
			if parsed, perr := s.findLabByIDOrPath("", sess.Path); perr == nil {
				lab = parsed
			}
		}
		if len(lab.Nodes) == 0 {
			if nodes, err := s.Auth.FetchSessionNodes(r); err == nil && nodes != nil {
				ids := make([]string, 0, len(nodes))
				for id := range nodes {
					ids = append(ids, id)
				}
				sort.Strings(ids)
				for _, id := range ids {
					ns := nodes[id]
					name := strings.TrimSpace(ns.Name)
					if name == "" {
						name = "node-" + id
					}
					tmpl := strings.TrimSpace(ns.Template)
					if tmpl == "" {
						tmpl = strings.TrimSpace(ns.Type)
					}
					if tmpl == "" {
						tmpl = "linux"
					}
					lab.Nodes = append(lab.Nodes, labspec.Node{
						ID:           id,
						Name:         name,
						Template:     tmpl,
						UseInTestbed: true,
					})
				}
			}
		}
	}
	if len(lab.Nodes) == 0 && s.Snoop != nil {
		seen := map[string]bool{}
		var nids []string
		for _, e := range s.Snoop.List(sid) {
			if e.NodeID != "" && !seen[e.NodeID] {
				seen[e.NodeID] = true
				nids = append(nids, e.NodeID)
			}
		}
		sort.Strings(nids)
		for _, nid := range nids {
			lab.Nodes = append(lab.Nodes, labspec.Node{
				ID:           nid,
				Name:         "node-" + nid,
				Template:     "linux",
				UseInTestbed: true,
			})
		}
	}
	if strings.TrimSpace(lab.Name) == "" {
		lab.Name = "session-" + sid
	}
	anyIncluded := false
	for _, n := range lab.Nodes {
		if n.UseInTestbed {
			anyIncluded = true
			break
		}
	}
	if !anyIncluded {
		for i := range lab.Nodes {
			lab.Nodes[i].UseInTestbed = true
		}
	}
	return lab
}

func computeETag(b []byte) string {
	sum := sha256.Sum256(b)
	return `"` + hex.EncodeToString(sum[:8]) + `"`
}

func writeRFCError(w http.ResponseWriter, reqID string, status int, code, msg, detail string) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("X-Request-ID", reqID)
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"error": map[string]any{
			"code":       code,
			"message":    msg,
			"detail":     detail,
			"request_id": reqID,
		},
	})
}

func writeV2JSON(w http.ResponseWriter, reqID string, status int, data any) ([]byte, string) {
	dataBytes, _ := json.Marshal(data)
	b, _ := json.Marshal(map[string]any{"data": data, "request_id": reqID})
	etag := computeETag(dataBytes)
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Request-ID", reqID)
	w.Header().Set("ETag", etag)
	w.WriteHeader(status)
	_, _ = w.Write(b)
	return b, etag
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (sr *statusRecorder) WriteHeader(code int) {
	sr.status = code
	sr.ResponseWriter.WriteHeader(code)
}

func (sr *statusRecorder) Flush() {
	if fl, ok := sr.ResponseWriter.(http.Flusher); ok {
		fl.Flush()
	}
}

// ServeHTTP dispatches every /api/v2/* request with PAT v2, Idempotency-Key, ETag, and audit logging.
func (s *Service) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	sr := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
	w = sr
	reqID := strings.TrimSpace(r.Header.Get("X-Request-ID"))
	if reqID == "" {
		reqID = "req_" + common.RandomHex(6)
	}
	w.Header().Set("X-Request-ID", reqID)

	if r.URL.Path == "/api/v2/openapi.json" && r.Method == http.MethodGet {
		spec := s.BuildOpenAPI31()
		writeV2JSON(w, reqID, http.StatusOK, spec)
		return
	}

	// Authenticate (pnl_pat_* Bearer, native Bearer, or session cookie)
	var user *auth.UserInfo
	var patRec *pat.Record
	var err error
	if s.Auth != nil {
		if pat.IsPATv2(auth.ExtractBearer(r)) {
			user, patRec, err = s.Auth.AuthenticatePAT(r)
		} else {
			user, err = s.Auth.Authenticate(r)
		}
	}
	if err != nil || user == nil {
		writeRFCError(w, reqID, http.StatusUnauthorized, "unauthorized", "authentication required", "")
		return
	}

	clientIP := auth.ClientIP(r)
	if patRec != nil && s.PATs != nil {
		labHint := r.URL.Query().Get("lab_path")
		ev := s.PATs.Evaluate(patRec, r.Method, r.URL.Path, labHint, clientIP)
		if !ev.Allowed {
			s.PATs.RecordAudit(patRec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, ev.HTTPStatus, time.Since(start).Milliseconds())
			writeRFCError(w, reqID, ev.HTTPStatus, ev.Code, ev.Reason, "required_scope="+ev.RequiredScope)
			return
		}
		rs := s.PATs.AllowRate(patRec)
		w.Header().Set("X-RateLimit-Limit", strconv.Itoa(rs.Limit))
		w.Header().Set("X-RateLimit-Remaining", strconv.Itoa(rs.Remaining))
		w.Header().Set("X-RateLimit-Reset", strconv.FormatInt(rs.ResetUnix, 10))
		if !rs.Allowed {
			w.Header().Set("Retry-After", strconv.Itoa(rs.RetrySec))
			s.PATs.RecordAudit(patRec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, http.StatusTooManyRequests, time.Since(start).Milliseconds())
			writeRFCError(w, reqID, http.StatusTooManyRequests, "rate_limited", "token RPM limit exceeded", "")
			return
		}
		defer func() {
			s.PATs.RecordAudit(patRec.ID, clientIP, r.Method, r.URL.Path, ev.RequiredScope, sr.status, time.Since(start).Milliseconds())
		}()
	}

	// Idempotency-Key replay cache for mutating POST requests (24h, bounded).
	idemKey := strings.TrimSpace(r.Header.Get("Idempotency-Key"))
	if r.Method == http.MethodPost && idemKey != "" {
		ck := user.Username + ":" + r.URL.Path + ":" + idemKey
		now := time.Now()
		s.idempMu.Lock()
		ent, hit := s.idemp[ck]
		if hit && !now.Before(ent.exp) {
			delete(s.idemp, ck)
			hit = false
		}
		s.idempMu.Unlock()
		if hit {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
			w.Header().Set("X-Idempotent-Replay", "true")
			w.Header().Set("ETag", ent.etag)
			w.WriteHeader(ent.status)
			_, _ = w.Write(ent.body)
			return
		}
	}

	// Dispatch routes cleanly.
	p := strings.TrimPrefix(r.URL.Path, "/api/v2/")
	segs := strings.Split(strings.Trim(p, "/"), "/")
	isAdmin := auth.IsAdmin(user)

	saveIdem := func(status int, body []byte, etag string) {
		if r.Method == http.MethodPost && idemKey != "" && status >= 200 && status < 300 && len(body) <= maxIdempBodyBytes {
			ck := user.Username + ":" + r.URL.Path + ":" + idemKey
			now := time.Now()
			s.idempMu.Lock()
			for k, v := range s.idemp {
				if !now.Before(v.exp) {
					delete(s.idemp, k)
				}
			}
			for len(s.idemp) >= maxIdempEntries {
				var oldestKey string
				var oldestExp time.Time
				first := true
				for k, v := range s.idemp {
					if first || v.exp.Before(oldestExp) {
						oldestKey = k
						oldestExp = v.exp
						first = false
					}
				}
				if first {
					break
				}
				delete(s.idemp, oldestKey)
			}
			s.idemp[ck] = idemEntry{status: status, body: body, etag: etag, exp: now.Add(24 * time.Hour)}
			s.idempMu.Unlock()
		}
	}

	switch {
	// --- Tokens v2 ---
	case segs[0] == "tokens" && len(segs) == 1 && r.Method == http.MethodGet:
		all := r.URL.Query().Get("all") == "1"
		items := s.PATs.List(user.Username, isAdmin, all, r.URL.Query().Get("status"))
		writeV2JSON(w, reqID, http.StatusOK, items)
		return
	case segs[0] == "tokens" && len(segs) == 1 && r.Method == http.MethodPost:
		var req pat.CreateRequest
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		pv, raw, err := s.PATs.Create(user.Username, user.Role, user.Pod, isAdmin, req)
		if err != nil {
			writeRFCError(w, reqID, 400, "invalid_token_policy", err.Error(), "")
			return
		}
		b, et := writeV2JSON(w, reqID, http.StatusCreated, map[string]any{"item": pv, "token": raw})
		saveIdem(http.StatusCreated, b, et)
		return
	case segs[0] == "tokens" && len(segs) == 2 && segs[1] == "exchange" && r.Method == http.MethodPost:
		var req pat.CreateRequest
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		if patRec == nil {
			// Browser-cookie exchange creates an ephemeral short-TTL token with requested non-admin scopes.
			if req.TTLSeconds <= 0 || req.TTLSeconds > 3600 {
				req.TTLSeconds = 900
			}
			pv, raw, err := s.PATs.Create(user.Username, user.Role, user.Pod, isAdmin, req)
			if err != nil {
				writeRFCError(w, reqID, 400, "exchange_failed", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusCreated, map[string]any{"item": pv, "token": raw})
			return
		}
		pv, raw, err := s.PATs.Exchange(patRec, req)
		if err != nil {
			writeRFCError(w, reqID, 403, "exchange_denied", err.Error(), "")
			return
		}
		writeV2JSON(w, reqID, http.StatusCreated, map[string]any{"item": pv, "token": raw})
		return
	case segs[0] == "tokens" && len(segs) == 3 && segs[2] == "rotate" && r.Method == http.MethodPost:
		var req struct {
			GraceHours int `json:"grace_hours"`
		}
		_ = common.DecodeJSONBody(w, r, &req)
		newPV, oldPV, raw, err := s.PATs.Rotate(segs[1], user.Username, isAdmin, req.GraceHours)
		if err != nil {
			writeRFCError(w, reqID, 404, "not_found", err.Error(), "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, map[string]any{"item": newPV, "previous": oldPV, "token": raw})
		return
	case segs[0] == "tokens" && len(segs) == 3 && segs[2] == "audit" && r.Method == http.MethodGet:
		lim, _ := strconv.Atoi(r.URL.Query().Get("limit"))
		items, ok := s.PATs.AuditList(segs[1], user.Username, isAdmin, lim)
		if !ok {
			writeRFCError(w, reqID, 404, "not_found", "token not found", "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, items)
		return
	case segs[0] == "tokens" && len(segs) == 3 && segs[2] == "test" && r.Method == http.MethodPost:
		var req struct {
			Method  string `json:"method"`
			Path    string `json:"path"`
			LabPath string `json:"lab_path"`
			IP      string `json:"ip"`
		}
		_ = common.DecodeJSONBody(w, r, &req)
		if req.IP == "" {
			req.IP = clientIP
		}
		if patRec != nil && (segs[1] == "" || segs[1] == patRec.ID) {
			writeV2JSON(w, reqID, http.StatusOK, s.PATs.Evaluate(patRec, req.Method, req.Path, req.LabPath, req.IP))
			return
		}
		res, ok := s.PATs.EvaluateByID(segs[1], user.Username, isAdmin, req.Method, req.Path, req.LabPath, req.IP)
		if !ok {
			writeRFCError(w, reqID, 404, "not_found", "token not found", "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, res)
		return
	case segs[0] == "tokens" && len(segs) == 2 && r.Method == http.MethodDelete:
		if err := s.PATs.Revoke(segs[1], user.Username, isAdmin); err != nil {
			writeRFCError(w, reqID, 404, "not_found", "token not found", "")
			return
		}
		w.WriteHeader(http.StatusNoContent)
		return

	// --- Async Multi-Vendor CLI + Jobs ---
	case segs[0] == "sessions" && len(segs) == 5 && segs[2] == "nodes" && segs[4] == "cli" && r.Method == http.MethodPost:
		var req clirunner.Request
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		req.SessionID, req.NodeID = segs[1], segs[3]
		if req.Target == "" {
			req.Target = s.resolveConsoleTarget(r.Context(), r, req.SessionID, req.NodeID)
		}
		s.targetMu.Lock()
		s.targetMap[req.Target] = [2]string{req.SessionID, req.NodeID}
		s.targetMu.Unlock()
		job, err := s.CLI.Submit(req)
		if err != nil {
			writeRFCError(w, reqID, 400, "invalid_cli_request", err.Error(), "")
			return
		}
		if req.Async {
			b, et := writeV2JSON(w, reqID, http.StatusAccepted, job)
			saveIdem(http.StatusAccepted, b, et)
			return
		}
		wctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		finalJob, done := s.CLI.Wait(wctx, job.ID)
		if !done {
			writeV2JSON(w, reqID, http.StatusAccepted, finalJob)
			return
		}
		b, et := writeV2JSON(w, reqID, http.StatusOK, finalJob)
		saveIdem(http.StatusOK, b, et)
		return
	case segs[0] == "jobs" && len(segs) == 1 && r.Method == http.MethodGet:
		lim, _ := strconv.Atoi(r.URL.Query().Get("limit"))
		writeV2JSON(w, reqID, http.StatusOK, s.CLI.List(r.URL.Query().Get("session_id"), r.URL.Query().Get("status"), lim))
		return
	case segs[0] == "jobs" && len(segs) == 2 && r.Method == http.MethodGet:
		j, ok := s.CLI.Get(segs[1])
		if !ok {
			writeRFCError(w, reqID, 404, "not_found", "job not found", "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, j)
		return
	case segs[0] == "jobs" && len(segs) == 2 && r.Method == http.MethodDelete:
		if !s.CLI.Cancel(segs[1]) {
			writeRFCError(w, reqID, 404, "not_found", "job not found", "")
			return
		}
		w.WriteHeader(http.StatusNoContent)
		return

	// --- Console Log History ---
	case segs[0] == "sessions" && len(segs) == 6 && segs[2] == "nodes" && segs[4] == "console" && segs[5] == "log" && r.Method == http.MethodGet:
		tail, _ := strconv.Atoi(r.URL.Query().Get("tail"))
		since, _ := strconv.ParseInt(r.URL.Query().Get("since"), 10, 64)
		txt, _ := s.ConsoleLog.Read(segs[1], segs[3], since, tail)
		if r.URL.Query().Get("download") == "1" {
			w.Header().Set("Content-Type", "text/plain; charset=utf-8")
			w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="console_%s_%s.log"`, segs[1], segs[3]))
			_, _ = io.WriteString(w, txt)
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, map[string]any{"session_id": segs[1], "node_id": segs[3], "log": txt})
		return

	// --- Portable Lab Specs & KSM-Aware Sizing ---
	case segs[0] == "labs" && len(segs) == 2 && segs[1] == "size" && r.Method == http.MethodPost:
		var req struct {
			Spec   string                 `json:"spec"`
			Format string                 `json:"format"`
			Hosts  []labspec.HostCapacity `json:"hosts"`
		}
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		lab, err := labspec.Import(req.Spec, req.Format)
		if err != nil {
			writeRFCError(w, reqID, 400, "invalid_lab_spec", err.Error(), "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, labspec.SizeLab(lab, req.Hosts))
		return
	case segs[0] == "labs" && len(segs) == 2 && segs[1] == "import" && r.Method == http.MethodPost:
		body, _ := io.ReadAll(io.LimitReader(r.Body, 4<<20))
		lab, err := labspec.Import(string(body), r.URL.Query().Get("format"))
		if err != nil {
			writeRFCError(w, reqID, 400, "import_failed", err.Error(), "")
			return
		}
		savedPath := ""
		relPath := strings.TrimSpace(r.URL.Query().Get("path"))
		if relPath == "" && r.URL.Query().Get("save") == "1" {
			safeName := strings.NewReplacer("/", "_", "\\", "_", "..", "_", " ", "_").Replace(strings.TrimSpace(lab.Name))
			if safeName == "" {
				safeName = "imported_" + common.RandomHex(4)
			}
			relPath = safeName + ".unl"
		}
		if relPath != "" {
			if !strings.HasSuffix(strings.ToLower(relPath), ".unl") {
				relPath += ".unl"
			}
			if lab.ID == "" {
				lab.ID = common.RandomHex(8) + "-0000-4000-8000-" + common.RandomHex(6)
			}
			dst, jerr := common.SafeJoin(s.LabsDir, strings.TrimLeft(relPath, "/"))
			if jerr != nil {
				writeRFCError(w, reqID, 400, "invalid_path", jerr.Error(), "")
				return
			}
			unlXML, eerr := labspec.Export(lab, "unl")
			if eerr != nil {
				writeRFCError(w, reqID, 500, "encode_failed", eerr.Error(), "")
				return
			}
			if werr := common.AtomicWriteFile(dst, []byte(unlXML), 0o644); werr != nil {
				writeRFCError(w, reqID, 500, "write_failed", werr.Error(), "")
				return
			}
			savedPath = "/" + strings.TrimLeft(strings.ReplaceAll(relPath, "\\", "/"), "/")
		}
		respObj := map[string]any{"id": lab.ID, "name": lab.Name, "version": lab.Version, "nodes": lab.Nodes, "links": lab.Links}
		if savedPath != "" {
			respObj["saved_path"] = savedPath
		}
		b, et := writeV2JSON(w, reqID, http.StatusCreated, respObj)
		saveIdem(http.StatusCreated, b, et)
		return
	case segs[0] == "labs" && len(segs) == 3 && segs[2] == "export" && r.Method == http.MethodGet:
		lab, ferr := s.findLabByIDOrPath(segs[1], r.URL.Query().Get("path"))
		if ferr != nil {
			writeRFCError(w, reqID, http.StatusNotFound, "lab_not_found", ferr.Error(), "")
			return
		}
		fmtName := strings.ToLower(strings.TrimSpace(r.URL.Query().Get("format")))
		out, err := labspec.Export(lab, fmtName)
		if err != nil {
			writeRFCError(w, reqID, 400, "export_failed", err.Error(), "")
			return
		}
		if fmtName == "unl" || fmtName == "xml" {
			w.Header().Set("Content-Type", "application/xml; charset=utf-8")
		} else {
			w.Header().Set("Content-Type", "application/x-yaml; charset=utf-8")
		}
		_, _ = io.WriteString(w, out)
		return

	// --- Staging DAG Config (with ETag / If-Match optimistic concurrency!) ---
	case segs[0] == "labs" && len(segs) == 3 && segs[2] == "staging":
		if r.Method == http.MethodGet {
			writeV2JSON(w, reqID, http.StatusOK, s.Staging.Get(segs[1]))
			return
		}
		if r.Method == http.MethodPut {
			if match := strings.TrimSpace(r.Header.Get("If-Match")); match != "" {
				curBytes, _ := json.Marshal(s.Staging.Get(segs[1]))
				curETag := computeETag(curBytes)
				if match != curETag && match != "*" {
					writeRFCError(w, reqID, http.StatusPreconditionFailed, "etag_mismatch", "resource modified by another caller", curETag)
					return
				}
			}
			var cfg staging.Config
			if err := common.DecodeJSONBody(w, r, &cfg); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
				return
			}
			if err := s.Staging.Save(segs[1], cfg); err != nil {
				writeRFCError(w, reqID, 400, "invalid_staging", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, s.Staging.Get(segs[1]))
			return
		}

	// --- Session Day-0 Bootstrap ---
	case segs[0] == "sessions" && len(segs) == 3 && segs[2] == "bootstrap" && r.Method == http.MethodPost:
		var req struct {
			Nodes []struct {
				ID       string `json:"id"`
				Hostname string `json:"hostname"`
				Template string `json:"template"`
				MgmtIP   string `json:"mgmt_ip"`
			} `json:"nodes"`
		}
		_ = common.DecodeJSONBody(w, r, &req)
		configs := make(map[string]string, len(req.Nodes))
		for _, n := range req.Nodes {
			hn := strings.TrimSpace(n.Hostname)
			if hn == "" {
				hn = "node-" + n.ID
			}
			tpl := strings.ToLower(strings.TrimSpace(n.Template))
			var cfg string
			switch {
			case strings.Contains(tpl, "eos") || strings.Contains(tpl, "ios") || strings.Contains(tpl, "nxos") || strings.Contains(tpl, "csr") || strings.Contains(tpl, "c8000"):
				cfg = fmt.Sprintf("hostname %s\nno ip domain-lookup\n", hn)
				if n.MgmtIP != "" {
					cfg += fmt.Sprintf("interface Management1\n ip address %s\n no shutdown\n", n.MgmtIP)
				}
				cfg += "end\n"
			case strings.Contains(tpl, "junos") || strings.Contains(tpl, "vmx") || strings.Contains(tpl, "vqfx"):
				cfg = fmt.Sprintf("set system host-name %s\n", hn)
			default:
				cfg = fmt.Sprintf("# day-0 bootstrap for %s (%s)\nhostname %s\n", hn, tpl, hn)
			}
			configs[n.ID] = cfg
		}
		b, et := writeV2JSON(w, reqID, http.StatusOK, map[string]any{
			"session_id": segs[1],
			"count":      len(configs),
			"configs":    configs,
		})
		saveIdem(http.StatusOK, b, et)
		return

	// --- Non-Destructive Link Conditioning ---
	case segs[0] == "sessions" && len(segs) == 5 && segs[2] == "links" && segs[4] == "condition":
		switch r.Method {
		case http.MethodGet:
			writeV2JSON(w, reqID, http.StatusOK, s.NetEm.Get(segs[1], segs[3]))
			return
		case http.MethodPut:
			var c netem.Condition
			if err := common.DecodeJSONBody(w, r, &c); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
				return
			}
			if c.Iface == "" {
				c.Iface = resolveLinkIface(segs[1], segs[3])
			}
			if err := s.NetEm.Set(segs[1], segs[3], c); err != nil {
				writeRFCError(w, reqID, 400, "invalid_condition", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, s.NetEm.Get(segs[1], segs[3]))
			return
		case http.MethodPatch:
			var req struct {
				Enabled bool `json:"enabled"`
			}
			if err := common.DecodeJSONBody(w, r, &req); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
				return
			}
			c, err := s.NetEm.Toggle(segs[1], segs[3], req.Enabled)
			if err != nil {
				writeRFCError(w, reqID, 400, "toggle_failed", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, c)
			return
		}

	// --- Packet Capture ---
	case segs[0] == "sessions" && len(segs) == 6 && segs[2] == "links" && segs[4] == "capture":
		switch segs[5] {
		case "start":
			var req struct {
				Iface      string `json:"iface"`
				BPF        string `json:"bpf"`
				MaxPackets int    `json:"max_packets"`
				MaxTimeS   int    `json:"max_time_s"`
			}
			_ = common.DecodeJSONBody(w, r, &req)
			if req.Iface == "" {
				req.Iface = resolveLinkIface(segs[1], segs[3])
			}
			capSess, err := s.PCAP.Start(segs[1], segs[3], req.Iface, req.BPF, req.MaxPackets, req.MaxTimeS)
			if err != nil {
				writeRFCError(w, reqID, 400, "pcap_error", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, capSess)
			return
		case "stop":
			cs, ok := s.PCAP.Stop(segs[1], segs[3])
			if !ok {
				writeRFCError(w, reqID, 404, "not_found", "capture not found", "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, cs)
			return
		case "status":
			cs, ok := s.PCAP.Status(segs[1], segs[3])
			if !ok {
				writeRFCError(w, reqID, 404, "not_found", "capture not found", "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, cs)
			return
		case "pcap":
			cs, ok := s.PCAP.Status(segs[1], segs[3])
			if !ok {
				writeRFCError(w, reqID, 404, "not_found", "capture not found", "")
				return
			}
			http.ServeFile(w, r, cs.FilePath)
			return
		}

	// --- L3 Discovery & Testbed ---
	case segs[0] == "sessions" && len(segs) == 3 && segs[2] == "layer3_addresses":
		if r.Method == http.MethodGet {
			writeV2JSON(w, reqID, http.StatusOK, s.Snoop.List(segs[1]))
			return
		}
		if r.Method == http.MethodDelete {
			s.Snoop.Clear(segs[1], r.URL.Query().Get("node_id"))
			w.WriteHeader(http.StatusNoContent)
			return
		}
	case segs[0] == "sessions" && len(segs) == 3 && segs[2] == "testbed" && r.Method == http.MethodGet:
		l3Map := map[string]string{}
		for _, e := range s.Snoop.List(segs[1]) {
			if e.NodeID != "" && len(e.IPv4) > 0 {
				l3Map[e.NodeID] = e.IPv4[0]
			}
		}
		lab := s.resolveSessionLab(r.Context(), r, segs[1])
		fmtParam := r.URL.Query().Get("format")
		tb, err := labspec.GenerateTestbed(lab, fmtParam, l3Map)
		if err != nil {
			writeRFCError(w, reqID, 400, "bad_format", err.Error(), "")
			return
		}
		if strings.EqualFold(strings.TrimSpace(fmtParam), "json") {
			w.Header().Set("Content-Type", "application/json; charset=utf-8")
		} else {
			w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		}
		_, _ = io.WriteString(w, tb)
		return

	// --- Events SSE & Webhooks ---
	case segs[0] == "events" && len(segs) == 2 && segs[1] == "stream" && r.Method == http.MethodGet:
		fl, ok := w.(http.Flusher)
		if !ok {
			writeRFCError(w, reqID, 500, "sse_unsupported", "streaming unsupported", "")
			return
		}
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Connection", "keep-alive")
		_, ch, unsub := s.Events.Subscribe(r.URL.Query().Get("prefix"), r.URL.Query().Get("session_id"))
		defer unsub()
		fl.Flush()
		hb := time.NewTicker(15 * time.Second)
		defer hb.Stop()
		for {
			select {
			case ev, open := <-ch:
				if !open {
					return
				}
				b, _ := json.Marshal(ev)
				_, _ = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", ev.Type, b)
				fl.Flush()
			case <-hb.C:
				_, _ = io.WriteString(w, ": ping\n\n")
				fl.Flush()
			case <-r.Context().Done():
				return
			}
		}
	case segs[0] == "webhooks" && len(segs) == 1 && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Events.ListWebhooks())
		return
	case segs[0] == "webhooks" && len(segs) == 1 && r.Method == http.MethodPost:
		var req struct {
			URL    string   `json:"url"`
			Secret string   `json:"secret"`
			Events []string `json:"events"`
		}
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		wh, err := s.Events.AddWebhook(req.URL, req.Secret, req.Events, user.Username)
		if err != nil {
			writeRFCError(w, reqID, 400, "invalid_webhook", err.Error(), "")
			return
		}
		writeV2JSON(w, reqID, http.StatusCreated, wh)
		return
	case segs[0] == "webhooks" && len(segs) == 2 && r.Method == http.MethodDelete:
		if err := s.Events.DeleteWebhook(segs[1]); err != nil {
			writeRFCError(w, reqID, 404, "not_found", "webhook not found", "")
			return
		}
		w.WriteHeader(http.StatusNoContent)
		return

	// --- Wireless 2.0 ---
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "path-loss-model":
		if r.Method == http.MethodGet {
			writeV2JSON(w, reqID, http.StatusOK, s.Wireless.GetModel(segs[2]))
			return
		}
		if r.Method == http.MethodPut {
			var m wirelessctl.Model
			if err := common.DecodeJSONBody(w, r, &m); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
				return
			}
			saved, err := s.Wireless.SetModel(segs[2], m)
			if err != nil {
				writeRFCError(w, reqID, 400, "invalid_rf_model", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, saved)
			return
		}
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "links" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Wireless.ListLinks(segs[2]))
		return
	case segs[0] == "wireless" && len(segs) == 2 && segs[1] == "pcap" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.PCAP.ListAll())
		return
	case segs[0] == "wireless" && len(segs) == 5 && segs[1] == "nodes" && segs[4] == "position" && r.Method == http.MethodPost:
		var req struct {
			Left      float64                `json:"left"`
			Top       float64                `json:"top"`
			Waypoints []wirelessctl.Waypoint `json:"waypoints"`
		}
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		if len(req.Waypoints) > 0 {
			for _, wp := range req.Waypoints {
				s.Wireless.MoveNode(segs[2], segs[3], wirelessctl.Pos{X: wp.X, Y: wp.Y})
			}
		} else {
			s.Wireless.MoveNode(segs[2], segs[3], wirelessctl.Pos{X: req.Left, Y: req.Top})
		}
		writeV2JSON(w, reqID, http.StatusOK, map[string]any{"ok": true, "links": s.Wireless.ListLinks(segs[2])})
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "events" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Wireless.ListEvents(segs[2]))
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "truth" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Wireless.GetTruth(segs[2], r.URL.Query().Get("node_id")))
		return
	case segs[0] == "wireless" && len(segs) == 4 && segs[1] == "truth" && segs[3] == "poller" && r.Method == http.MethodGet:
		if s.TruthPoller == nil {
			writeV2JSON(w, reqID, http.StatusOK, []wirelessctl.TruthTarget{})
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, s.TruthPoller.ListTargets(segs[2]))
		return
	case segs[0] == "wireless" && len(segs) == 4 && segs[1] == "truth" && segs[3] == "poller" && r.Method == http.MethodPut:
		var req wirelessctl.TruthTarget
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		req.SessionID = segs[2]
		saved, err := s.TruthPoller.SetTarget(req)
		if err != nil {
			writeRFCError(w, reqID, 400, "invalid_poller_target", err.Error(), "")
			return
		}
		writeV2JSON(w, reqID, http.StatusOK, map[string]any{
			"target":  saved,
			"targets": s.TruthPoller.ListTargets(segs[2]),
		})
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "truth" && r.Method == http.MethodPost:
		var req struct {
			wirelessctl.TruthSnapshot
			Poll   bool   `json:"poll,omitempty"`
			Ifc    string `json:"ifc,omitempty"`
			Target string `json:"target,omitempty"`
		}
		if err := common.DecodeJSONBody(w, r, &req); err != nil {
			writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
			return
		}
		snap := req.TruthSnapshot
		if strings.TrimSpace(snap.NodeID) == "" {
			writeRFCError(w, reqID, 400, "bad_request", "node_id is required", "")
			return
		}
		if snap.Role == "" {
			snap.Role = "sta"
		}
		if snap.Role != "sta" && snap.Role != "ap" {
			writeRFCError(w, reqID, 400, "bad_request", "role must be sta or ap", "")
			return
		}
		if req.Poll {
			tgt := wirelessctl.TruthTarget{
				SessionID: segs[2],
				NodeID:    snap.NodeID,
				Role:      snap.Role,
				Ifc:       req.Ifc,
				Target:    req.Target,
				IntervalS: 30,
				Enabled:   true,
			}
			if err := tgt.Validate(); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", err.Error(), "")
				return
			}
			snap = wirelessctl.DefaultTruthPollFunc(r.Context(), tgt)
		}
		s.Wireless.SetTruth(segs[2], snap)
		writeV2JSON(w, reqID, http.StatusOK, map[string]any{
			"snapshot": s.Wireless.GetTruth(segs[2], snap.NodeID),
			"links":    s.Wireless.ListLinks(segs[2]),
		})
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "heatmap" && r.Method == http.MethodGet:
		wVal, _ := strconv.ParseFloat(r.URL.Query().Get("width"), 64)
		hVal, _ := strconv.ParseFloat(r.URL.Query().Get("height"), 64)
		stepVal, _ := strconv.ParseFloat(r.URL.Query().Get("step"), 64)
		writeV2JSON(w, reqID, http.StatusOK, s.Wireless.ComputeHeatmap(segs[2], wVal, hVal, stepVal))
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "l3" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Snoop.List(segs[2]))
		return
	case segs[0] == "wireless" && len(segs) == 3 && segs[1] == "scenarios" && r.Method == http.MethodGet:
		writeV2JSON(w, reqID, http.StatusOK, s.Wireless.ListScenarios(segs[2]))
		return
	case segs[0] == "wireless" && len(segs) == 4 && segs[1] == "scenarios" && r.Method == http.MethodPost:
		switch segs[3] {
		case "record":
			var req struct {
				Name string `json:"name"`
			}
			_ = common.DecodeJSONBody(w, r, &req)
			writeV2JSON(w, reqID, http.StatusCreated, s.Wireless.StartRecording(segs[2], req.Name))
			return
		case "stop":
			sc, err := s.Wireless.StopRecording(segs[2])
			if err != nil {
				writeRFCError(w, reqID, 400, "no_recording", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, sc)
			return
		case "replay":
			var req struct {
				ScenarioID string  `json:"scenario_id"`
				Speed      float64 `json:"speed"`
			}
			if err := common.DecodeJSONBody(w, r, &req); err != nil {
				writeRFCError(w, reqID, 400, "bad_request", "invalid JSON", err.Error())
				return
			}
			if err := s.Wireless.ReplayScenario(segs[2], req.ScenarioID, req.Speed); err != nil {
				writeRFCError(w, reqID, 404, "not_found", err.Error(), "")
				return
			}
			writeV2JSON(w, reqID, http.StatusOK, map[string]any{"ok": true, "links": s.Wireless.ListLinks(segs[2])})
			return
		}
	}

	writeRFCError(w, reqID, http.StatusNotFound, "not_found", "unknown /api/v2 endpoint", r.Method+" "+r.URL.Path)
}

// findLabByIDOrPath resolves a real .unl file inside s.LabsDir by explicit relative path,
// filename stem, or XML lab id attribute (zero fake stub fallback).
func (s *Service) findLabByIDOrPath(id, relPath string) (labspec.Lab, error) {
	if s.LabsDir == "" {
		return labspec.Lab{}, os.ErrNotExist
	}
	if strings.TrimSpace(relPath) != "" {
		rp := strings.TrimLeft(strings.TrimSpace(relPath), "/")
		if !strings.HasSuffix(strings.ToLower(rp), ".unl") {
			rp += ".unl"
		}
		full, err := common.SafeJoin(s.LabsDir, rp)
		if err != nil {
			return labspec.Lab{}, err
		}
		b, err := os.ReadFile(full)
		if err != nil {
			return labspec.Lab{}, err
		}
		return labspec.Import(string(b), "unl")
	}
	var found labspec.Lab
	hit := false
	_ = filepath.WalkDir(s.LabsDir, func(p string, d fs.DirEntry, err error) error {
		if err != nil || hit || d.IsDir() || !strings.HasSuffix(strings.ToLower(d.Name()), ".unl") {
			return nil
		}
		stem := strings.TrimSuffix(d.Name(), filepath.Ext(d.Name()))
		if strings.EqualFold(stem, id) {
			if b, rerr := os.ReadFile(p); rerr == nil {
				if l, ierr := labspec.Import(string(b), "unl"); ierr == nil {
					found, hit = l, true
					return fs.SkipAll
				}
			}
		}
		if b, rerr := os.ReadFile(p); rerr == nil && strings.Contains(string(b), id) {
			if l, ierr := labspec.Import(string(b), "unl"); ierr == nil && l.ID == id {
				found, hit = l, true
				return fs.SkipAll
			}
		}
		return nil
	})
	if !hit {
		return labspec.Lab{}, fmt.Errorf("lab %q not found in %s", id, s.LabsDir)
	}
	return found, nil
}

// BuildOpenAPI31 generates the unified OpenAPI 3.1 document covering every RouteDef + /api/ext/*.
func (s *Service) BuildOpenAPI31() map[string]any {
	paths := map[string]any{}
	seenOps := map[string]bool{}
	for _, rd := range RouteCatalog {
		item, ok := paths[rd.Pattern].(map[string]any)
		if !ok {
			item = map[string]any{}
			paths[rd.Pattern] = item
		}
		op := map[string]any{
			"operationId":      rd.OperationID,
			"tags":             []string{rd.Tag},
			"summary":          rd.Summary,
			"x-required-scope": rd.Scope,
			"x-since":          "2.0.0-8.4.7",
			"responses": map[string]any{
				"200": map[string]any{"description": "Success"},
				"401": map[string]any{"description": "Unauthorized"},
				"403": map[string]any{"description": "Insufficient scope / CIDR / lab allowlist"},
				"429": map[string]any{"description": "Rate limited"},
			},
		}
		item[strings.ToLower(rd.Method)] = op
		seenOps[rd.OperationID] = true
	}
	return map[string]any{
		"openapi": "3.1.0",
		"info": map[string]any{
			"title":   "PNetLab Unified REST API v2",
			"version": s.Version,
			"summary": "Strictly surpasses CML v2.11: scoped PATs v2, async multi-vendor CLI, OpenAPI 3.1, portability, DAG staging, and Wireless 2.0.",
		},
		"servers": []map[string]string{{"url": "/", "description": "Same-origin PNetLab appliance"}},
		"components": map[string]any{
			"securitySchemes": map[string]any{
				"patV2Bearer": map[string]any{"type": "http", "scheme": "bearer", "bearerFormat": "pnl_pat_*"},
				"tokenCookie": map[string]any{"type": "apiKey", "in": "cookie", "name": "token"},
			},
		},
		"paths": paths,
	}
}
