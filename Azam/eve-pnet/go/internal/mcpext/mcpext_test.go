package mcpext

import (
	"encoding/json"
	"testing"

	"eve-pnet/internal/pcapctl"
	"eve-pnet/internal/snoop"
	"eve-pnet/internal/wirelessctl"
)

func TestAllWirelessMCPTools(t *testing.T) {
	if len(WirelessTools) != 11 {
		t.Fatalf("expected 11 wireless MCP tools, got %d", len(WirelessTools))
	}
	ws := wirelessctl.NewStore(t.TempDir(), snoop.NewStore())
	pm := pcapctl.NewManager(t.TempDir())
	seen := map[string]bool{}
	for _, td := range WirelessTools {
		if seen[td.Name] {
			t.Fatalf("duplicate tool %q", td.Name)
		}
		seen[td.Name] = true
		if !IsWirelessTool(td.Name) {
			t.Fatalf("tool %q should match IsWirelessTool", td.Name)
		}
	}

	// Set model -> get model -> move -> links -> heatmap -> record/stop/replay -> truth -> events
	if res, ok := CallTool(ws, pm, "wireless_set_model", json.RawMessage(`{"session_id":"1","model":{"channel_width_mhz":80,"path_loss_exp_n":3.1}}`)); !ok || res == nil {
		t.Fatalf("wireless_set_model failed: %v %v", res, ok)
	}
	if _, ok := CallTool(ws, pm, "wireless_get_model", json.RawMessage(`{"session_id":"1"}`)); !ok {
		t.Fatal("wireless_get_model failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_move_node", json.RawMessage(`{"session_id":"1","node_id":"sta1","left":100,"top":150}`)); !ok {
		t.Fatal("wireless_move_node failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_list_links", json.RawMessage(`{"session_id":"1"}`)); !ok {
		t.Fatal("wireless_list_links failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_heatmap_check", json.RawMessage(`{"session_id":"1"}`)); !ok {
		t.Fatal("wireless_heatmap_check failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_truth", json.RawMessage(`{"session_id":"1","node_id":"sta1"}`)); !ok {
		t.Fatal("wireless_truth failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_roam_events", json.RawMessage(`{"session_id":"1"}`)); !ok {
		t.Fatal("wireless_roam_events failed")
	}
	if _, ok := CallTool(ws, pm, "wireless_record_scenario", json.RawMessage(`{"session_id":"1","action":"start","name":"ci-roam"}`)); !ok {
		t.Fatal("wireless_record_scenario start failed")
	}
	scRaw, ok := CallTool(ws, pm, "wireless_record_scenario", json.RawMessage(`{"session_id":"1","action":"stop"}`))
	if !ok {
		t.Fatal("wireless_record_scenario stop failed")
	}
	if sc, ok := scRaw.(*wirelessctl.Scenario); ok && sc.ID != "" {
		b, _ := json.Marshal(map[string]any{"session_id": "1", "scenario_id": sc.ID, "speed": 2})
		if _, ok := CallTool(ws, pm, "wireless_replay_scenario", b); !ok {
			t.Fatal("wireless_replay_scenario failed")
		}
	}
	startRaw, ok := CallTool(ws, pm, "wireless_start_pcap", json.RawMessage(`{"session_id":"1","iface":"lo","bpf":"icmp","max_packets":5}`))
	if !ok {
		t.Fatal("wireless_start_pcap failed")
	}
	if cs, isCS := startRaw.(*pcapctl.Session); !isCS || cs.ID == "" {
		t.Fatalf("expected real *pcapctl.Session from wireless_start_pcap, got %#v", startRaw)
	}
	stopRaw, ok := CallTool(ws, pm, "wireless_stop_pcap", json.RawMessage(`{"session_id":"1"}`))
	if !ok {
		t.Fatal("wireless_stop_pcap failed")
	}
	if cs, isCS := stopRaw.(*pcapctl.Session); !isCS || cs.State == "" {
		t.Fatalf("expected real *pcapctl.Session from wireless_stop_pcap, got %#v", stopRaw)
	}
	if _, ok := CallTool(ws, pm, "non_wireless_tool", json.RawMessage(`{}`)); ok {
		t.Fatal("expected non_wireless_tool to return false")
	}
}
