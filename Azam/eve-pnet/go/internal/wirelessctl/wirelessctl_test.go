package wirelessctl

import (
	"math"
	"testing"
	"time"
)

func TestPhysicsWallsWidthNoiseAndRFTraceReplay(t *testing.T) {
	st := NewStore(t.TempDir(), nil)
	m := DefaultModel()
	m.Band = "6"
	m.PSCOnly = true
	m.PerNodeOverrides["1"] = NodeOverride{Role: "ap", TxDBM: 20, Band: "6", Channel: 37, ChannelWidthMHz: 80, AzimuthDeg: 0, BeamwidthDeg: 120, AntennaGainDBi: 4}
	m.Obstacles = []Obstacle{{ID: "w1", Kind: "concrete", LossDB: 12, X1: 100, Y1: -100, X2: 100, Y2: 100}}

	// Channel width noise floor rises +3.01 dB per doubling.
	n20 := EffectiveNoiseFloorDBm(-95, 20)
	n40 := EffectiveNoiseFloorDBm(-95, 40)
	n80 := EffectiveNoiseFloorDBm(-95, 80)
	n160 := EffectiveNoiseFloorDBm(-95, 160)
	for _, pair := range [][2]float64{{n20, n40}, {n40, n80}, {n80, n160}} {
		diff := pair[1] - pair[0]
		if math.Abs(diff-3.01) > 0.1 {
			t.Fatalf("expected +3.0 dB noise floor doubling, got %f (%v -> %v)", diff, pair[0], pair[1])
		}
	}

	// Non-PSC 6 GHz channel rejected when psc_only=true.
	if err := ValidateChannel("6", 3, 80, true, true); err == nil {
		t.Fatal("expected non-PSC 6 GHz channel rejection")
	}
	// 2.4 GHz > 40 MHz rejected even when channel=0 (model-level validation).
	if err := ValidateChannel("2.4", 0, 80, false, true); err == nil {
		t.Fatal("expected 2.4 GHz 80 MHz rejection with ch=0")
	}

	saved, err := st.SetModel("7", m)
	if err != nil {
		t.Fatalf("SetModel: %v", err)
	}
	if saved.Version != 1 {
		t.Fatalf("expected version 1, got %d", saved.Version)
	}
	if math.Abs(saved.DeauthThresholdDBM-(-90.0)) > 0.01 {
		t.Fatalf("expected deauth_threshold_dbm=-90.0, got %f", saved.DeauthThresholdDBM)
	}

	// Verify wall loss exactly 12.0 dB.
	noWall := m
	noWall.Obstacles = nil
	r1, _, _ := ComputeRSSI(noWall, "1", Pos{0, 0}, Pos{200, 0}, true)
	r2, _, _ := ComputeRSSI(m, "1", Pos{0, 0}, Pos{200, 0}, true)
	if math.Abs((r1-r2)-12.0) > 0.05 {
		t.Fatalf("expected 12.0 dB concrete wall loss, got %f (clear=%f wall=%f)", r1-r2, r1, r2)
	}

	// Directional front-to-back delta (behind AP at 180 deg must be materially weaker).
	front, _, _ := ComputeRSSI(noWall, "1", Pos{0, 0}, Pos{100, 0}, true)
	back, _, _ := ComputeRSSI(noWall, "1", Pos{0, 0}, Pos{-100, 0}, true)
	if front-back < 15.0 {
		t.Fatalf("expected >=15 dB directional front-to-back delta, got %f", front-back)
	}

	// Persistence across store reload (beats CML 2.11 restart-loss bug).
	st2 := NewStore(t.TempDir(), nil)
	st2.dir = st.dir
	reloaded := st2.GetModel("7")
	if len(reloaded.Obstacles) != 1 || reloaded.Obstacles[0].LossDB != 12 {
		t.Fatalf("model did not persist cleanly: %+v", reloaded)
	}

	// Deterministic .rftrace record & replay + roaming handoff.
	m2 := DefaultModel()
	m2.PerNodeOverrides["1"] = NodeOverride{Role: "ap", TxDBM: 20}
	m2.PerNodeOverrides["2"] = NodeOverride{Role: "ap", TxDBM: 20}
	m2.PerNodeOverrides["3"] = NodeOverride{Role: "client"}
	_, _ = st.SetModel("9", m2)
	st.MoveNode("9", "1", Pos{0, 0})
	st.MoveNode("9", "2", Pos{400, 0})
	sc := st.StartRecording("9", "walk-ap1-to-ap2")
	st.MoveNode("9", "3", Pos{20, 0})
	st.MoveNode("9", "3", Pos{380, 0})
	stopped, err := st.StopRecording("9")
	if err != nil || stopped.ID != sc.ID || len(stopped.Events) < 2 {
		t.Fatalf("StopRecording failed: %+v err=%v", stopped, err)
	}
	if err := st.ReplayScenario("9", stopped.ID, 5.0); err != nil {
		t.Fatalf("ReplayScenario failed: %v", err)
	}
	// Truth divergence check.
	st.SetTruth("9", TruthSnapshot{NodeID: "3", Role: "sta", Authorized: false})
	links := st.ListLinks("9")
	if len(links) != 1 || !links[0].TruthVerified || !links[0].DivergenceFlag {
		t.Fatalf("expected truth divergence flagged, got %+v", links)
	}
}

func TestDeterministicShadowFading(t *testing.T) {
	m := DefaultModel()
	m.ShadowFadingSigmaDB = 4.0
	r1, _, _ := ComputeRSSIPair(m, "10", "ap1", "sta1", Pos{100, 100}, Pos{220, 100}, true)
	r2, _, _ := ComputeRSSIPair(m, "10", "ap1", "sta1", Pos{100, 100}, Pos{220, 100}, true)
	if r1 != r2 {
		t.Fatalf("expected deterministic shadow fading, got %v != %v", r1, r2)
	}
	base, _, _ := ComputeRSSI(m, "ap1", Pos{100, 100}, Pos{220, 100}, true)
	if r1 == base {
		t.Fatalf("expected shadow fading offset to adjust RSSI from baseline %v", base)
	}
}

func TestScenariosReloadFromDiskAndReplayPacing(t *testing.T) {
	dataDir := t.TempDir()
	st1 := NewStore(dataDir, nil)
	m := DefaultModel()
	m.PerNodeOverrides["1"] = NodeOverride{Role: "ap", TxDBM: 20}
	m.PerNodeOverrides["2"] = NodeOverride{Role: "client"}
	if _, err := st1.SetModel("15", m); err != nil {
		t.Fatal(err)
	}
	st1.MoveNode("15", "1", Pos{0, 0})
	sc := st1.StartRecording("15", "timed-walk")
	st1.MoveNode("15", "2", Pos{50, 0})
	time.Sleep(45 * time.Millisecond)
	st1.MoveNode("15", "2", Pos{250, 0})
	stopped, err := st1.StopRecording("15")
	if err != nil || stopped.ID != sc.ID || len(stopped.Events) < 2 {
		t.Fatalf("StopRecording: err=%v sc=%+v", err, stopped)
	}

	// Simulate restart: NewStore against the same dataDir must reload saved scenarios.
	st2 := NewStore(dataDir, nil)
	list := st2.ListScenarios("15")
	if len(list) != 1 || list[0].ID != stopped.ID {
		t.Fatalf("expected reloaded scenario %s, got %+v", stopped.ID, list)
	}

	// Replay at speed=0.5 should take at least ~60ms (45ms / 0.5 = 90ms).
	start := time.Now()
	if err := st2.ReplayScenario("15", stopped.ID, 0.5); err != nil {
		t.Fatalf("ReplayScenario after reload: %v", err)
	}
	elapsed := time.Since(start)
	if elapsed < 50*time.Millisecond {
		t.Fatalf("expected paced replay >=50ms at speed=0.5, took %v", elapsed)
	}
}
