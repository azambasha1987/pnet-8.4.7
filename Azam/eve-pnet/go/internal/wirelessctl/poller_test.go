package wirelessctl

import (
	"context"
	"sync/atomic"
	"testing"
	"time"
)

func TestTruthPollerUpdatesAndPersists(t *testing.T) {
	dir := t.TempDir()
	st := NewStore(dir, nil)
	var calls atomic.Int32
	tp := NewTruthPoller(st, dir, func(ctx context.Context, tgt TruthTarget) TruthSnapshot {
		calls.Add(1)
		return TruthSnapshot{
			NodeID:     tgt.NodeID,
			Role:       tgt.Role,
			WPAState:   "COMPLETED",
			SSID:       "CORP-WIFI",
			Authorized: true,
		}
	})
	tp.tickEvery = 40 * time.Millisecond

	if _, err := tp.SetTarget(TruthTarget{SessionID: "12", NodeID: "2", Role: "sta", Ifc: "wlan0;id", Enabled: true, IntervalS: 5}); err == nil {
		t.Fatal("expected invalid ifc rejection")
	}
	if _, err := tp.SetTarget(TruthTarget{SessionID: "12", NodeID: "2", Role: "sta", Ifc: "wlan0", Target: "127.0.0.1:32769", Enabled: true, IntervalS: 5}); err != nil {
		t.Fatalf("SetTarget: %v", err)
	}
	tp.Start()
	defer tp.Stop()

	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		if calls.Load() >= 1 && len(st.GetTruth("12", "2")) == 1 {
			break
		}
		time.Sleep(30 * time.Millisecond)
	}
	if calls.Load() < 1 {
		t.Fatalf("expected poller to invoke PollFunc, got %d", calls.Load())
	}
	snaps := st.GetTruth("12", "2")
	if len(snaps) != 1 || !snaps[0].Authorized || snaps[0].SSID != "CORP-WIFI" {
		t.Fatalf("unexpected truth snapshot: %+v", snaps)
	}

	// Verify target persists across poller reload.
	tp2 := NewTruthPoller(st, dir, nil)
	list := tp2.ListTargets("12")
	if len(list) != 1 || list[0].NodeID != "2" {
		t.Fatalf("expected persisted target, got %+v", list)
	}

	// Verify disable removes target from disk.
	if _, err := tp.SetTarget(TruthTarget{SessionID: "12", NodeID: "2", Enabled: false}); err != nil {
		t.Fatalf("disable target: %v", err)
	}
	tp3 := NewTruthPoller(st, dir, nil)
	if got := tp3.ListTargets("12"); len(got) != 0 {
		t.Fatalf("expected empty targets after disable, got %+v", got)
	}
}

func TestTruthPollerSkipsBusySnapshot(t *testing.T) {
	dir := t.TempDir()
	st := NewStore(dir, nil)
	st.SetTruth("5", TruthSnapshot{NodeID: "1", Role: "sta", Authorized: true, WPAState: "COMPLETED"})
	tp := NewTruthPoller(st, dir, func(ctx context.Context, tgt TruthTarget) TruthSnapshot {
		return TruthSnapshot{NodeID: tgt.NodeID, Role: tgt.Role, Busy: true, Error: "console busy"}
	})
	tp.pollDue(make(chan struct{}), time.Now())
	snaps := st.GetTruth("5", "1")
	if len(snaps) != 1 || !snaps[0].Authorized || snaps[0].Busy {
		t.Fatalf("expected busy poll to preserve prior authorized truth, got %+v", snaps)
	}
}
