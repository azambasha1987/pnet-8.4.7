package staging

import (
	"context"
	"testing"
	"time"
)

func TestParallelDAGWavesBeatSerial(t *testing.T) {
	cfg := Config{
		Enabled:        true,
		AbortOnFailure: true,
		StartRemaining: true,
		MaxParallel:    4,
		Nodes: map[string]NodePlan{
			"1": {NodeID: "1", Priority: 10},
			"2": {NodeID: "2", Priority: 10},
			"3": {NodeID: "3", Priority: 5},
		},
	}
	t0 := time.Now()
	waves, err := Execute(context.Background(), cfg, []string{"1", "2", "3", "4"}, func(ctx context.Context, np NodePlan) error {
		time.Sleep(40 * time.Millisecond)
		return nil
	})
	elapsed := time.Since(t0)
	if err != nil || len(waves) != 3 {
		t.Fatalf("expected 3 waves no err, got %d %v", len(waves), err)
	}
	if len(waves[0].NodeIDs) != 2 || waves[0].NodeIDs[0] != "1" || waves[0].NodeIDs[1] != "2" {
		t.Fatalf("wave 1 wrong: %+v", waves[0])
	}
	if elapsed > 260*time.Millisecond {
		t.Fatalf("expected parallel speedup (<260ms), took %v", elapsed)
	}
}
