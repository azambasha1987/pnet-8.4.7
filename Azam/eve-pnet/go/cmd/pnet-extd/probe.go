package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/common"
)

var (
	probeHostRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.\-]{0,252}$`)
)

type probeRequest struct {
	SrcNodeID string `json:"src_node_id"`
	SrcName   string `json:"src_name"`
	Dst       string `json:"dst"`
	Proto     string `json:"proto"` // icmp | tcp | udp | dns | http | trace
	Port      int    `json:"port"`
	Count     int    `json:"count"`
	Size      int    `json:"size"`
	DF        bool   `json:"df"`
	DNSServer string `json:"dns_server"`
}

func validateProbeTarget(dst string) (isIP bool, isV6 bool, clean string, err error) {
	clean = strings.TrimSpace(dst)
	if clean == "" || len(clean) > 253 {
		return false, false, "", errors.New("destination IP or hostname required")
	}
	if ip := net.ParseIP(clean); ip != nil {
		return true, ip.To4() == nil, ip.String(), nil
	}
	if !probeHostRe.MatchString(clean) {
		return false, false, "", errors.New("invalid destination IP or hostname")
	}
	return false, false, clean, nil
}

// buildProbeCommand constructs a strictly typed, shell-injection-safe probe command per OS family.
func buildProbeCommand(osHint string, req probeRequest) (cmd string, err error) {
	isIP, isV6, dst, err := validateProbeTarget(req.Dst)
	if err != nil {
		return "", err
	}
	proto := strings.ToLower(strings.TrimSpace(req.Proto))
	if proto == "" {
		proto = "icmp"
	}
	count := req.Count
	if count <= 0 {
		count = 2
	}
	if count > 5 {
		count = 5
	}
	size := req.Size
	if size < 0 {
		size = 0
	}
	maxSize := 9188
	if isV6 {
		maxSize = 9168
	}
	if size > maxSize {
		size = maxSize
	}
	port := req.Port
	if port < 0 || port > 65535 {
		return "", errors.New("port must be 1..65535")
	}
	if (proto == "tcp" || proto == "udp") && port == 0 {
		port = 80
	}
	if proto == "http" && port == 0 {
		port = 80
	}
	dnsSrv := ""
	if strings.TrimSpace(req.DNSServer) != "" {
		if ip := net.ParseIP(strings.TrimSpace(req.DNSServer)); ip == nil {
			return "", errors.New("invalid dns_server IP")
		} else {
			dnsSrv = ip.String()
		}
	}

	switch osHint {
	case "vpcs":
		switch proto {
		case "icmp":
			if !isIP {
				return "", errors.New("VPCS ICMP probe requires an IP address")
			}
			c := fmt.Sprintf("ping %s -c %d", dst, count)
			if size > 0 {
				c += fmt.Sprintf(" -l %d", size)
			}
			if req.DF {
				c += " -D"
			}
			return c, nil
		case "tcp":
			if !isIP {
				return "", errors.New("VPCS TCP probe requires an IP address")
			}
			return fmt.Sprintf("ping %s -P 6 -p %d -c %d", dst, port, count), nil
		case "udp":
			if !isIP {
				return "", errors.New("VPCS UDP probe requires an IP address")
			}
			return fmt.Sprintf("ping %s -P 17 -p %d -c %d", dst, port, count), nil
		case "trace":
			if !isIP {
				return "", errors.New("VPCS trace probe requires an IP address")
			}
			return fmt.Sprintf("trace %s -m 8", dst), nil
		case "http":
			if isV6 {
				return fmt.Sprintf("curl -sS -m 3 -o /dev/null -w 'HTTP %%{http_code}\\n' http://[%s]:%d/", dst, port), nil
			}
			return fmt.Sprintf("curl -sS -m 3 -o /dev/null -w 'HTTP %%{http_code}\\n' http://%s:%d/", dst, port), nil
		case "dns":
			if dnsSrv != "" {
				return fmt.Sprintf("nslookup %s %s", dst, dnsSrv), nil
			}
			return fmt.Sprintf("nslookup %s", dst), nil
		default:
			return "", errors.New("unsupported VPCS probe protocol: " + proto)
		}

	case "ios", "nxos", "eos":
		switch proto {
		case "icmp":
			if osHint == "eos" || osHint == "nxos" {
				c := fmt.Sprintf("ping %s repeat %d", dst, count)
				if size > 0 {
					c += fmt.Sprintf(" packet-size %d", size)
				}
				return c, nil
			}
			c := fmt.Sprintf("ping %s repeat %d timeout 2", dst, count)
			if size >= 36 {
				c += fmt.Sprintf(" size %d", size)
			}
			if req.DF && !isV6 {
				c += " df-bit"
			}
			return c, nil
		case "trace":
			return fmt.Sprintf("traceroute %s timeout 2 probe 1", dst), nil
		default:
			return "", fmt.Errorf("%s supports icmp and trace probes cleanly over console; use a Linux or VPCS-NG host for %s", strings.ToUpper(osHint), strings.ToUpper(proto))
		}

	case "asa":
		switch proto {
		case "icmp":
			return fmt.Sprintf("ping %s repeat %d", dst, count), nil
		case "trace":
			return fmt.Sprintf("traceroute %s", dst), nil
		default:
			return "", fmt.Errorf("ASAv supports icmp and trace probes; use a Linux or VPCS-NG host for %s", strings.ToUpper(proto))
		}

	case "linux":
		switch proto {
		case "icmp":
			bin := "ping"
			if isV6 {
				bin = "ping -6"
			}
			c := fmt.Sprintf("%s -c %d -W 2", bin, count)
			if size > 0 {
				c += fmt.Sprintf(" -s %d", size)
			}
			if req.DF && !isV6 {
				c += " -M do"
			}
			return c + " " + dst, nil
		case "trace":
			return fmt.Sprintf("traceroute -m 8 -q 1 -w 2 %s 2>/dev/null || tracepath -m 8 %s", dst, dst), nil
		case "tcp":
			return fmt.Sprintf("nc -zv -w 2 %s %d 2>&1 || timeout 3 bash -c 'exec 3<>/dev/tcp/%s/%d' 2>&1 && echo OPEN || echo CLOSED", dst, port, dst, port), nil
		case "udp":
			return fmt.Sprintf("nc -zuv -w 2 %s %d 2>&1 || echo UDP_SENT", dst, port), nil
		case "http":
			if isV6 {
				return fmt.Sprintf("curl -sS -m 3 -o /dev/null -w 'HTTP %%{http_code}\\n' http://[%s]:%d/ 2>&1", dst, port), nil
			}
			return fmt.Sprintf("curl -sS -m 3 -o /dev/null -w 'HTTP %%{http_code}\\n' http://%s:%d/ 2>&1", dst, port), nil
		case "dns":
			if dnsSrv != "" {
				return fmt.Sprintf("nslookup %s %s 2>&1", dst, dnsSrv), nil
			}
			return fmt.Sprintf("nslookup %s 2>&1", dst), nil
		default:
			return "", errors.New("unsupported Linux probe protocol: " + proto)
		}

	default:
		return "", errors.New("source node template does not support active probes")
	}
}

func probeSucceeded(proto, out string) bool {
	low := strings.ToLower(out)
	switch proto {
	case "icmp":
		if strings.Contains(low, "success rate is ") {
			return !strings.Contains(low, "success rate is 0 percent")
		}
		if strings.Contains(low, "100% packet loss") || strings.Contains(low, "100% loss") || strings.Contains(low, "not reachable") {
			return false
		}
		if strings.Contains(low, "timed out") && !strings.Contains(low, "bytes from") {
			return false
		}
		return strings.Contains(low, "bytes from") || strings.Contains(low, "0% packet loss") || strings.Contains(low, "0% loss") || strings.Contains(low, "reply from")
	case "http":
		return strings.Contains(low, "http 2") || strings.Contains(low, "http 3") || strings.Contains(low, "http 4")
	case "tcp":
		return strings.Contains(low, "succeeded") || strings.Contains(low, "open") || strings.Contains(low, "bytes from") || strings.Contains(low, "seq=")
	case "udp":
		return !strings.Contains(low, "invalid") && !strings.Contains(low, "not reachable") && strings.TrimSpace(out) != ""
	case "dns":
		return strings.Contains(low, "address:") || strings.Contains(low, "answer")
	case "trace":
		return strings.TrimSpace(out) != "" && !strings.Contains(low, "invalid")
	default:
		return strings.TrimSpace(out) != ""
	}
}

// --- GET /api/ext/probe/targets ---

func (s *server) handleProbeTargets(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		common.WriteErr(w, http.StatusMethodNotAllowed, "GET required")
		return
	}
	_, _, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	nodes, err := s.auth.FetchSessionNodes(r)
	if err != nil {
		common.WriteErr(w, http.StatusBadGateway, "failed to load session nodes")
		return
	}
	type targetItem struct {
		NodeID    string `json:"node_id"`
		Name      string `json:"name"`
		Template  string `json:"template"`
		Type      string `json:"type"`
		OSHint    string `json:"os_hint"`
		Supported bool   `json:"supported"`
		Status    int    `json:"status"`
	}
	items := make([]targetItem, 0, len(nodes))
	for id, n := range nodes {
		if n.Status != 2 { // PNetLab running status == 2
			continue
		}
		osHint, sup := resolveOSHint(n.Template, n.Type)
		items = append(items, targetItem{
			NodeID:    id,
			Name:      n.Name,
			Template:  n.Template,
			Type:      n.Type,
			OSHint:    osHint,
			Supported: sup,
			Status:    n.Status,
		})
	}
	sort.Slice(items, func(i, j int) bool {
		ni, ei := strconv.Atoi(items[i].NodeID)
		nj, ej := strconv.Atoi(items[j].NodeID)
		if ei == nil && ej == nil {
			return ni < nj
		}
		return items[i].Name < items[j].Name
	})
	common.WriteOK(w, "probe targets", map[string]any{"nodes": items})
}

// --- POST /api/ext/probe ---

func (s *server) handleProbeSend(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	_, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	var req probeRequest
	if err := common.DecodeJSONBodyLimit(w, r, 16<<10, &req); err != nil && !errors.Is(err, io.EOF) {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	nodes, err := s.auth.FetchSessionNodes(r)
	if err != nil {
		common.WriteErr(w, http.StatusBadGateway, "failed to load session nodes")
		return
	}
	srcID := strings.TrimSpace(req.SrcNodeID)
	var node auth.NodeSummary
	found := false
	if srcID != "" {
		if n, exists := nodes[srcID]; exists {
			node, found = n, true
		}
	}
	if !found && strings.TrimSpace(req.SrcName) != "" {
		want := strings.ToLower(strings.TrimSpace(req.SrcName))
		for id, n := range nodes {
			if strings.ToLower(strings.TrimSpace(n.Name)) == want {
				srcID, node, found = id, n, true
				break
			}
		}
	}
	if !found {
		common.WriteErr(w, http.StatusNotFound, "source node not found in active lab session")
		return
	}
	osHint, supported := resolveOSHint(node.Template, node.Type)
	if !supported {
		common.WriteErr(w, http.StatusBadRequest, "source node template does not support active probes")
		return
	}
	cmd, err := buildProbeCommand(osHint, req)
	if err != nil {
		common.WriteErr(w, http.StatusBadRequest, err.Error())
		return
	}
	addr, err := s.resolveNodeConsoleAddr(r.Context(), sess, node, srcID)
	if err != nil {
		common.WriteErr(w, http.StatusConflict, err.Error())
		return
	}
	t0 := time.Now()
	cctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()
	rawMap, err := s.runConsoleBatchMux(cctx, addr, osHint, []string{cmd}, false)
	out := rawMap[cmd]
	if err != nil && out == "" {
		common.WriteErr(w, http.StatusGatewayTimeout, "probe execution failed: "+err.Error())
		return
	}
	proto := strings.ToLower(strings.TrimSpace(req.Proto))
	if proto == "" {
		proto = "icmp"
	}
	respPort := req.Port
	if proto != "tcp" && proto != "udp" && proto != "http" {
		respPort = 0
	}
	common.WriteOK(w, "probe executed", map[string]any{
		"src_node_id": srcID,
		"src_name":    node.Name,
		"os_hint":     osHint,
		"proto":       proto,
		"dst":         strings.TrimSpace(req.Dst),
		"port":        respPort,
		"cmd":         cmd,
		"output":      out,
		"ok":          probeSucceeded(proto, out),
		"duration_ms": time.Since(t0).Milliseconds(),
	})
}
