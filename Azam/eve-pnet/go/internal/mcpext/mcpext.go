package mcpext

import (
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"strings"

	"eve-pnet/internal/common"
	"eve-pnet/internal/netem"
	"eve-pnet/internal/pcapctl"
	"eve-pnet/internal/wirelessctl"
)

// sysClassNetDir is overridable in unit tests.
var sysClassNetDir = "/sys/class/net"

// resolveWirelessCaptureIface prefers real mon*/wlan* capture interfaces (<=15 chars)
// and falls back to bounded "vunl<sid>_wifi" only when <=15 chars (Linux IFNAMSIZ).
func resolveWirelessCaptureIface(sid string) (string, error) {
	if entries, err := os.ReadDir(sysClassNetDir); err == nil {
		var mons, wlans []string
		for _, e := range entries {
			name := e.Name()
			if netem.ValidateIface(name) != nil {
				continue
			}
			switch {
			case strings.HasPrefix(name, "mon"):
				mons = append(mons, name)
			case strings.HasPrefix(name, "wlan"):
				wlans = append(wlans, name)
			}
		}
		if len(mons) > 0 {
			sort.Strings(mons)
			return mons[0], nil
		}
		if len(wlans) > 0 {
			sort.Strings(wlans)
			return wlans[0], nil
		}
	}
	cand := "vunl" + strings.TrimSpace(sid) + "_wifi"
	if len(cand) <= 15 && netem.ValidateIface(cand) == nil {
		return cand, nil
	}
	return "", fmt.Errorf("no valid <=15-char wireless capture interface for session %q", sid)
}

// ToolDef defines one additive MCP tool exposed seamlessly on /mcp/.
type ToolDef struct {
	Name        string         `json:"name"`
	Description string         `json:"description"`
	InputSchema map[string]any `json:"inputSchema"`
}

// WirelessTools lists all 11 additive wireless MCP tools (beats CML 2.11!).
var WirelessTools = []ToolDef{
	{Name: "wireless_get_model", Description: "Read the persisted RF path-loss model, walls, channel width, and per-AP overrides for a lab session.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_set_model", Description: "Update and persist the per-lab RF model (walls, antennas, channel width, 6 GHz PSC, DFS, min_signal_threshold_dbm).", InputSchema: map[string]any{"type": "object", "required": []string{"session_id", "model"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "model": map[string]any{"type": "object"}}}},
	{Name: "wireless_list_links", Description: "List live frame-derived AP<->STA wireless links including RSSI DL/UL, SNR, auth state, and truth divergence.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_move_node", Description: "Move a wireless node instantaneously (<50ms) to trigger realistic roaming.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id", "node_id", "left", "top"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "node_id": map[string]any{"type": "string"}, "left": map[string]any{"type": "number"}, "top": map[string]any{"type": "number"}}}},
	{Name: "wireless_start_pcap", Description: "Start a radiotap 802.11 packet capture for a session.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "bpf": map[string]any{"type": "string"}}}},
	{Name: "wireless_stop_pcap", Description: "Stop an active 802.11 packet capture.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_roam_events", Description: "List structured assoc, reassoc, 4way_ok, 4way_fail, and range_deauth events.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_heatmap_check", Description: "Compute RSSI/SNR coverage heatmap grid respecting walls, antennas, and channel width.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_truth", Description: "Read cached/live guest 802.11 truth state (wpa_cli/hostapd_cli) to catch failed 4-way handshakes.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "node_id": map[string]any{"type": "string"}}}},
	{Name: "wireless_record_scenario", Description: "Start or stop recording a deterministic .rftrace wireless scenario.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id", "action"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "action": map[string]any{"type": "string"}, "name": map[string]any{"type": "string"}}}},
	{Name: "wireless_replay_scenario", Description: "Replay a saved .rftrace wireless scenario deterministically for CI regressions.", InputSchema: map[string]any{"type": "object", "required": []string{"session_id", "scenario_id"}, "properties": map[string]any{"session_id": map[string]any{"type": "string"}, "scenario_id": map[string]any{"type": "string"}, "speed": map[string]any{"type": "number"}}}},
}

// IsWirelessTool checks whether name belongs to mcpext.
func IsWirelessTool(name string) bool {
	return strings.HasPrefix(name, "wireless_")
}

var readOnlyWirelessToolSet = map[string]bool{
	"wireless_get_model":     true,
	"wireless_list_links":    true,
	"wireless_roam_events":   true,
	"wireless_heatmap_check": true,
	"wireless_truth":         true,
}

// IsReadOnlyWirelessTool reports whether a wireless_* tool is strictly read-only.
func IsReadOnlyWirelessTool(name string) bool {
	return readOnlyWirelessToolSet[name]
}

// ReadOnlyWirelessTools lists the 5 non-mutating wireless MCP tools exposed to read-only tokens.
var ReadOnlyWirelessTools = func() []ToolDef {
	out := make([]ToolDef, 0, len(readOnlyWirelessToolSet))
	for _, t := range WirelessTools {
		if readOnlyWirelessToolSet[t.Name] {
			out = append(out, t)
		}
	}
	return out
}()

// CallTool executes one additive wireless MCP tool directly against wirelessctl.Store and pcapctl.Manager.
func CallTool(st *wirelessctl.Store, pcapMgr *pcapctl.Manager, name string, rawArgs json.RawMessage) (any, bool) {
	if st == nil || !IsWirelessTool(name) {
		return nil, false
	}
	var args map[string]any
	_ = json.Unmarshal(rawArgs, &args)
	str := func(k string) string {
		if v, ok := args[k].(string); ok {
			return v
		}
		return ""
	}
	num := func(k string) float64 {
		if v, ok := args[k].(float64); ok {
			return v
		}
		return 0
	}
	sid := str("session_id")
	switch name {
	case "wireless_get_model":
		return st.GetModel(sid), true
	case "wireless_set_model":
		b, _ := json.Marshal(args["model"])
		var m wirelessctl.Model
		if err := json.Unmarshal(b, &m); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		saved, err := st.SetModel(sid, m)
		if err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return saved, true
	case "wireless_list_links":
		return st.ListLinks(sid), true
	case "wireless_move_node":
		st.MoveNode(sid, str("node_id"), wirelessctl.Pos{X: num("left"), Y: num("top")})
		return map[string]any{"ok": true, "links": st.ListLinks(sid)}, true
	case "wireless_roam_events":
		return st.ListEvents(sid), true
	case "wireless_heatmap_check":
		return st.ComputeHeatmap(sid, 1000, 600, 50), true
	case "wireless_truth":
		return st.GetTruth(sid, str("node_id")), true
	case "wireless_record_scenario":
		if str("action") == "stop" {
			sc, err := st.StopRecording(sid)
			if err != nil {
				return map[string]any{"error": err.Error()}, true
			}
			return sc, true
		}
		return st.StartRecording(sid, str("name")), true
	case "wireless_replay_scenario":
		sp := num("speed")
		if sp <= 0 {
			sp = 1
		}
		if err := st.ReplayScenario(sid, str("scenario_id"), sp); err != nil {
			return map[string]any{"error": err.Error()}, true
		}
		return map[string]any{"ok": true, "links": st.ListLinks(sid)}, true
	case "wireless_start_pcap":
		if pcapMgr == nil {
			return map[string]any{"ok": false, "error": "pcap manager unavailable", "session_id": sid}, true
		}
		if !common.ValidNodeID(sid) {
			return map[string]any{"ok": false, "error": "invalid session_id", "session_id": sid}, true
		}
		_, hasIface := args["iface"]
		iface := strings.TrimSpace(str("iface"))
		if hasIface {
			if iface == "" {
				return map[string]any{"ok": false, "error": "iface cannot be empty", "session_id": sid}, true
			}
			if err := netem.ValidateIface(iface); err != nil {
				return map[string]any{"ok": false, "error": err.Error(), "session_id": sid}, true
			}
		} else {
			var rerr error
			iface, rerr = resolveWirelessCaptureIface(sid)
			if rerr != nil {
				return map[string]any{"ok": false, "error": rerr.Error(), "session_id": sid}, true
			}
		}
		maxPkts := int(num("max_packets"))
		maxTimeS := int(num("max_time_s"))
		cs, err := pcapMgr.Start(sid, "wifi", iface, str("bpf"), maxPkts, maxTimeS)
		if err != nil {
			return map[string]any{"ok": false, "error": err.Error()}, true
		}
		return cs, true
	case "wireless_stop_pcap":
		if pcapMgr == nil {
			return map[string]any{"ok": false, "error": "pcap manager unavailable", "session_id": sid}, true
		}
		if !common.ValidNodeID(sid) {
			return map[string]any{"ok": false, "error": "invalid session_id", "session_id": sid}, true
		}
		cs, ok := pcapMgr.Stop(sid, "wifi")
		if !ok {
			return map[string]any{"ok": false, "error": "no active wireless capture for session", "session_id": sid}, true
		}
		return cs, true
	default:
		return nil, false
	}
}
