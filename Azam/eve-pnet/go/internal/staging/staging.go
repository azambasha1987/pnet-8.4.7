package staging

import (
	"context"
	"errors"
	"path/filepath"
	"sort"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

// ProbeSpec defines how readiness of a staged node is verified before the next wave boots.
type ProbeSpec struct {
	Type     string `json:"type"` // delay | tcp_port | console_regex | icmp
	Value    string `json:"value,omitempty"`
	TimeoutS int    `json:"timeout_s,omitempty"`
}

// NodePlan stores boot priority and readiness probe per node ID.
type NodePlan struct {
	NodeID   string    `json:"node_id"`
	Priority int       `json:"priority"` // higher boots first
	Probe    ProbeSpec `json:"probe,omitempty"`
}

// Config persists parallel DAG wave staging rules for one lab.
type Config struct {
	Enabled        bool                `json:"enabled"`
	AbortOnFailure bool                `json:"abort_on_failure"`
	StartRemaining bool                `json:"start_remaining"`
	MaxParallel    int                 `json:"max_parallel"`
	Nodes          map[string]NodePlan `json:"nodes"`
}

// Store persists per-lab staging configs atomically.
type Store struct {
	mu  sync.RWMutex
	dir string
}

// NewStore creates a staging config store under dir.
func NewStore(dir string) *Store {
	if dir == "" {
		dir = filepath.Join(common.DataRoot, "staging")
	}
	return &Store{dir: dir}
}

func (s *Store) Get(labID string) Config {
	p, err := common.SafeJoin(s.dir, labID+".json")
	if err != nil {
		return Config{StartRemaining: true, MaxParallel: 4, Nodes: map[string]NodePlan{}}
	}
	var cfg Config
	if err := common.ReadJSONFile(p, &cfg); err != nil {
		return Config{StartRemaining: true, MaxParallel: 4, Nodes: map[string]NodePlan{}}
	}
	if cfg.MaxParallel <= 0 {
		cfg.MaxParallel = 4
	}
	if cfg.Nodes == nil {
		cfg.Nodes = map[string]NodePlan{}
	}
	return cfg
}

func (s *Store) Save(labID string, cfg Config) error {
	if !common.ValidUUID(labID) {
		return errors.New("invalid lab UUID")
	}
	if cfg.MaxParallel <= 0 {
		cfg.MaxParallel = 4
	}
	if cfg.MaxParallel > 32 {
		cfg.MaxParallel = 32
	}
	p, err := common.SafeJoin(s.dir, labID+".json")
	if err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	return common.AtomicWriteJSON(p, cfg, 0o640)
}

// ComputeWaves groups nodes by descending Priority (parallel waves beat CML's serial boot!).
func ComputeWaves(cfg Config, allNodeIDs []string) [][]NodePlan {
	groups := map[int][]NodePlan{}
	remaining := []NodePlan{}
	for _, id := range allNodeIDs {
		np, ok := cfg.Nodes[id]
		if ok && np.Priority > 0 {
			np.NodeID = id
			groups[np.Priority] = append(groups[np.Priority], np)
		} else if cfg.StartRemaining {
			remaining = append(remaining, NodePlan{NodeID: id, Priority: 0})
		}
	}
	prios := make([]int, 0, len(groups))
	for p := range groups {
		prios = append(prios, p)
	}
	sort.Sort(sort.Reverse(sort.IntSlice(prios)))
	waves := make([][]NodePlan, 0, len(prios)+1)
	for _, p := range prios {
		w := groups[p]
		sort.Slice(w, func(i, j int) bool { return w[i].NodeID < w[j].NodeID })
		waves = append(waves, w)
	}
	if len(remaining) > 0 {
		sort.Slice(remaining, func(i, j int) bool { return remaining[i].NodeID < remaining[j].NodeID })
		waves = append(waves, remaining)
	}
	return waves
}

// WaveResult reports execution outcomes for one parallel wave.
type WaveResult struct {
	Wave      int      `json:"wave"`
	NodeIDs   []string `json:"node_ids"`
	FailedIDs []string `json:"failed_ids,omitempty"`
	ElapsedMs int64    `json:"elapsed_ms"`
}

// Execute runs all waves in order, launching nodes inside each wave in parallel up to MaxParallel.
func Execute(ctx context.Context, cfg Config, allNodeIDs []string, startFn func(ctx context.Context, np NodePlan) error) ([]WaveResult, error) {
	waves := ComputeWaves(cfg, allNodeIDs)
	maxPar := cfg.MaxParallel
	if maxPar <= 0 {
		maxPar = 4
	}
	results := make([]WaveResult, 0, len(waves))
	for idx, w := range waves {
		start := time.Now()
		sem := make(chan struct{}, maxPar)
		var mu sync.Mutex
		var wg sync.WaitGroup
		wr := WaveResult{Wave: idx + 1}
		for _, np := range w {
			wr.NodeIDs = append(wr.NodeIDs, np.NodeID)
			wg.Add(1)
			go func(plan NodePlan) {
				defer wg.Done()
				sem <- struct{}{}
				defer func() { <-sem }()
				if err := startFn(ctx, plan); err != nil {
					mu.Lock()
					wr.FailedIDs = append(wr.FailedIDs, plan.NodeID)
					mu.Unlock()
				}
			}(np)
		}
		wg.Wait()
		wr.ElapsedMs = time.Since(start).Milliseconds()
		results = append(results, wr)
		if cfg.AbortOnFailure && len(wr.FailedIDs) > 0 {
			return results, context.Canceled
		}
	}
	return results, nil
}
