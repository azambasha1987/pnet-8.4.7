package wirelessctl

import (
	"encoding/json"
	"errors"
	"fmt"
	"hash/fnv"
	"math"
	"os"
	"path/filepath"
	"sort"
	"sync"
	"time"

	"eve-pnet/internal/common"
	"eve-pnet/internal/snoop"
)

// WallLossPresets provides realistic RF material attenuation (dB per crossing).
var WallLossPresets = map[string]float64{
	"glass":    2.0,
	"drywall":  3.0,
	"wood":     4.0,
	"brick":    8.0,
	"concrete": 12.0,
	"metal":    20.0,
}

// PSC6GHzChannels holds the Preferred Scanning Channels in the 6 GHz U-NII-5..8 bands.
var PSC6GHzChannels = map[int]bool{
	5: true, 21: true, 37: true, 53: true, 69: true, 85: true, 101: true,
	117: true, 133: true, 149: true, 165: true, 181: true, 197: true, 213: true, 229: true,
}

// DFS5GHzChannels holds 5 GHz UNII-2 / UNII-2e radar channels.
var DFS5GHzChannels = map[int]bool{
	52: true, 56: true, 60: true, 64: true,
	100: true, 104: true, 108: true, 112: true, 116: true, 120: true, 124: true, 128: true, 132: true, 136: true, 140: true, 144: true,
}

// Obstacle defines a 2D RF attenuation wall segment on the lab canvas.
type Obstacle struct {
	ID     string  `json:"id"`
	Kind   string  `json:"kind"` // glass | drywall | wood | brick | concrete | metal | custom
	LossDB float64 `json:"loss_db"`
	X1     float64 `json:"x1"`
	Y1     float64 `json:"y1"`
	X2     float64 `json:"x2"`
	Y2     float64 `json:"y2"`
}

// NodeOverride configures per-radio TX power, directional antenna, band, channel & width.
type NodeOverride struct {
	Role            string  `json:"role,omitempty"` // ap | client
	TxDBM           float64 `json:"tx_dbm,omitempty"`
	AntennaGainDBi  float64 `json:"antenna_gain_dbi,omitempty"`
	Band            string  `json:"band,omitempty"`              // 2.4 | 5 | 6
	Channel         int     `json:"channel,omitempty"`
	ChannelWidthMHz int     `json:"channel_width_mhz,omitempty"` // 20 | 40 | 80 | 160
	AzimuthDeg      float64 `json:"azimuth_deg,omitempty"`
	BeamwidthDeg    float64 `json:"beamwidth_deg,omitempty"` // 0 or >=360 = omnidirectional
	MLOLinks        []int   `json:"mlo_links,omitempty"`
}

// Model is the persisted per-lab RF configuration (survives service restarts!).
type Model struct {
	Enabled                 bool                    `json:"enabled"`
	Model                   string                  `json:"model"` // log_distance_wall
	MPerPx                  float64                 `json:"m_per_px"`
	TxDBMAP                 float64                 `json:"tx_dbm_ap"`
	TxDBMClient             float64                 `json:"tx_dbm_client"`
	PL0DB                   float64                 `json:"pl0_db"`
	PathLossExpN            float64                 `json:"path_loss_exp_n"`
	ThermalNoiseRef20MHzDBM float64                 `json:"thermal_noise_ref_20mhz_dbm"`
	NoiseFloorDBM           float64                 `json:"noise_floor_dbm"`
	ChannelWidthMHz         int                     `json:"channel_width_mhz"` // 20 | 40 | 80 | 160
	Band                    string                  `json:"band"`              // 2.4 | 5 | 6
	PSCOnly                 bool                    `json:"psc_only"`
	DFSEnabled              bool                    `json:"dfs_enabled"`
	RxSensitivityDBM        float64                 `json:"rx_sensitivity_dbm"`
	DeauthThresholdDBM      float64                 `json:"deauth_threshold_dbm,omitempty"`
	MinSignalThresholdDBM   float64                 `json:"min_signal_threshold_dbm"`
	ShadowFadingSigmaDB     float64                 `json:"shadow_fading_sigma_db"`
	HysteresisDB            float64                 `json:"hysteresis_db"`
	CoChannelInterference   bool                    `json:"co_channel_interference"`
	PerNodeOverrides        map[string]NodeOverride `json:"per_node_overrides,omitempty"`
	Obstacles               []Obstacle              `json:"obstacles,omitempty"`
	Version                 int                     `json:"version"`
}

// DefaultModel matches airhandler.py's existing physics defaults while enabling wall/width/6GHz upgrades.
func DefaultModel() Model {
	return Model{
		Enabled:                 true,
		Model:                   "log_distance_wall",
		MPerPx:                  0.07,
		TxDBMAP:                 20.0,
		TxDBMClient:             15.0,
		PL0DB:                   40.0,
		PathLossExpN:            2.8,
		ThermalNoiseRef20MHzDBM: -95.0,
		NoiseFloorDBM:           -95.0,
		ChannelWidthMHz:         20,
		Band:                    "5",
		PSCOnly:                 false,
		DFSEnabled:              true,
		RxSensitivityDBM:        -85.0,
		DeauthThresholdDBM:      -90.0,
		MinSignalThresholdDBM:   -82.0,
		ShadowFadingSigmaDB:     0.0,
		HysteresisDB:            3.0,
		CoChannelInterference:   true,
		PerNodeOverrides:        map[string]NodeOverride{},
		Obstacles:               []Obstacle{},
		Version:                 1,
	}
}

// EffectiveNoiseFloorDBm applies exact thermal noise rise: +10*log10(width/20) (~+3.01 dB per doubling).
func EffectiveNoiseFloorDBm(ref20MHzDBM float64, widthMHz int) float64 {
	if widthMHz <= 0 {
		widthMHz = 20
	}
	return math.Round((ref20MHzDBM+10.0*math.Log10(float64(widthMHz)/20.0))*100) / 100
}

// ValidateChannel checks 2.4/5/6 GHz width, PSC, and DFS rules.
func ValidateChannel(band string, ch, widthMHz int, pscOnly, dfsEnabled bool) error {
	switch widthMHz {
	case 0, 20, 40, 80, 160:
	default:
		return fmt.Errorf("invalid channel_width_mhz %d (allowed: 20, 40, 80, 160)", widthMHz)
	}
	if band == "2.4" && widthMHz > 40 {
		return errors.New("2.4 GHz supports max 40 MHz width")
	}
	if ch == 0 {
		return nil
	}
	switch band {
	case "2.4":
		if ch < 1 || ch > 14 {
			return fmt.Errorf("invalid 2.4 GHz channel %d", ch)
		}
	case "5":
		if !dfsEnabled && DFS5GHzChannels[ch] {
			return fmt.Errorf("5 GHz channel %d is DFS and dfs_enabled=false", ch)
		}
	case "6":
		if ch < 1 || ch > 233 {
			return fmt.Errorf("invalid 6 GHz channel %d", ch)
		}
		if pscOnly && !PSC6GHzChannels[ch] {
			return fmt.Errorf("6 GHz channel %d is not a PSC channel (psc_only=true)", ch)
		}
	}
	return nil
}

// Validate normalizes defaults and checks RF bounds.
func (m *Model) Validate() error {
	if m.MPerPx <= 0 {
		m.MPerPx = 0.07
	}
	if m.PL0DB == 0 {
		m.PL0DB = 40.0
	}
	if m.PathLossExpN == 0 {
		m.PathLossExpN = 2.8
	}
	if m.TxDBMAP == 0 {
		m.TxDBMAP = 20.0
	}
	if m.TxDBMClient == 0 {
		m.TxDBMClient = 15.0
	}
	if m.RxSensitivityDBM == 0 {
		m.RxSensitivityDBM = -85.0
	}
	// Mirrors pnet-airmesh deliverProb/RangeDeauth exact disconnect cutoff (rx_sensitivity_dbm - 5.0).
	if m.DeauthThresholdDBM == 0 {
		m.DeauthThresholdDBM = math.Round((m.RxSensitivityDBM-5.0)*100) / 100
	}
	if m.MinSignalThresholdDBM == 0 {
		m.MinSignalThresholdDBM = -82.0
	}
	if m.ChannelWidthMHz == 0 {
		m.ChannelWidthMHz = 20
	}
	if m.ThermalNoiseRef20MHzDBM == 0 {
		m.ThermalNoiseRef20MHzDBM = -95.0
	}
	if m.Band == "" {
		m.Band = "5"
	}
	if err := ValidateChannel(m.Band, 0, m.ChannelWidthMHz, m.PSCOnly, m.DFSEnabled); err != nil {
		return err
	}
	m.NoiseFloorDBM = EffectiveNoiseFloorDBm(m.ThermalNoiseRef20MHzDBM, m.ChannelWidthMHz)
	for i := range m.Obstacles {
		o := &m.Obstacles[i]
		if o.LossDB == 0 {
			if p, ok := WallLossPresets[o.Kind]; ok {
				o.LossDB = p
			}
		}
		if o.LossDB < 0 || o.LossDB > 60 {
			return fmt.Errorf("obstacle %q loss_db out of range (0..60)", o.ID)
		}
	}
	for id, ov := range m.PerNodeOverrides {
		b := ov.Band
		if b == "" {
			b = m.Band
		}
		w := ov.ChannelWidthMHz
		if w == 0 {
			w = m.ChannelWidthMHz
		}
		if err := ValidateChannel(b, ov.Channel, w, m.PSCOnly, m.DFSEnabled); err != nil {
			return fmt.Errorf("node %s: %w", id, err)
		}
	}
	return nil
}

// Pos represents a node's canvas coordinates.
type Pos struct {
	X float64 `json:"left"`
	Y float64 `json:"top"`
}

// Waypoint defines one automated roaming movement step.
type Waypoint struct {
	X       float64 `json:"left"`
	Y       float64 `json:"top"`
	DwellMs int     `json:"dwell_ms,omitempty"`
}

// LinkStat represents one live AP<->STA wireless association entry.
type LinkStat struct {
	APID           string  `json:"ap_id"`
	APBSSID        string  `json:"ap_bssid"`
	STAID          string  `json:"sta_id"`
	STAMAC         string  `json:"sta_mac"`
	SSID           string  `json:"ssid"`
	Band           string  `json:"band"`
	Channel        int     `json:"channel"`
	WidthMHz       int     `json:"channel_width_mhz"`
	FreqMHz        int     `json:"freq_mhz"`
	RSSIDLDBM      float64 `json:"rssi_dl_dbm"`
	RSSIULDBM      float64 `json:"rssi_ul_dbm"`
	SNRDB          float64 `json:"snr_db"`
	AuthState      string  `json:"auth_state"` // AUTHORIZED | ASSOC | DEAUTH | FAILED_4WAY
	TxFrames       int64   `json:"tx_frames"`
	RxFrames       int64   `json:"rx_frames"`
	DroppedFrames  int64   `json:"dropped_frames"`
	LastSeenTs     int64   `json:"last_seen_ts"`
	TruthVerified  bool    `json:"truth_verified"`
	DivergenceFlag bool    `json:"divergence_flag"`
}

// Event captures a roam, auth, deauth, wall toggle, or RSSI transition.
type Event struct {
	Ts        int64          `json:"ts"`
	OffsetMs  int64          `json:"offset_ms,omitempty"`
	Type      string         `json:"type"` // move | wall_update | model_update | assoc | reassoc | 4way_ok | 4way_fail | deauth | range_deauth
	NodeID    string         `json:"node_id,omitempty"`
	FromAP    string         `json:"from_ap,omitempty"`
	ToAP      string         `json:"to_ap,omitempty"`
	RSSIDBM   float64        `json:"rssi_dbm,omitempty"`
	Extra     map[string]any `json:"extra,omitempty"`
}

// Scenario (.rftrace) captures a deterministic, replayable wireless test sequence.
type Scenario struct {
	ID         string  `json:"id"`
	Name       string  `json:"name"`
	SessionID  string  `json:"session_id"`
	CreatedAt  int64   `json:"created_at"`
	InitialRF  Model   `json:"initial_rf"`
	Events     []Event `json:"events"`
	DurationMs int64   `json:"duration_ms"`
}

// TruthSnapshot caches pnet-wifi-truth.py output per node without stomping open user consoles.
type TruthSnapshot struct {
	NodeID      string `json:"node_id"`
	Role        string `json:"role"` // ap | sta
	WPAState    string `json:"wpa_state,omitempty"`
	SSID        string `json:"ssid,omitempty"`
	BSSID       string `json:"bssid,omitempty"`
	RSSI        *int   `json:"rssi,omitempty"`
	Authorized  bool   `json:"authorized"`
	Busy        bool   `json:"busy,omitempty"`
	Error       string `json:"error,omitempty"`
	CheckedAtTs int64  `json:"checked_at_ts"`
}

// HeatmapCell holds computed RSSI/SNR/best-AP for one floorplan grid point.
type HeatmapCell struct {
	X      float64 `json:"x"`
	Y      float64 `json:"y"`
	BestAP string  `json:"best_ap,omitempty"`
	RSSI   float64 `json:"rssi_dbm"`
	SNR    float64 `json:"snr_db"`
}

// --- Ray-segment geometry & RF math ---

func orientation(ax, ay, bx, by, cx, cy float64) float64 {
	return (by-ay)*(cx-bx) - (bx-ax)*(cy-by)
}

func segmentsIntersect(ax, ay, bx, by, cx, cy, dx, dy float64) bool {
	o1 := orientation(ax, ay, bx, by, cx, cy)
	o2 := orientation(ax, ay, bx, by, dx, dy)
	o3 := orientation(cx, cy, dx, dy, ax, ay)
	o4 := orientation(cx, cy, dx, dy, bx, by)
	if (o1 > 0) != (o2 > 0) && (o3 > 0) != (o4 > 0) {
		return true
	}
	return false
}

// WallLossDB sums attenuation across every obstacle intersected by segment (x1,y1)->(x2,y2).
func WallLossDB(obstacles []Obstacle, x1, y1, x2, y2 float64) float64 {
	total := 0.0
	for _, ob := range obstacles {
		if segmentsIntersect(x1, y1, x2, y2, ob.X1, ob.Y1, ob.X2, ob.Y2) {
			total += ob.LossDB
		}
	}
	return total
}

// AntennaGainDB computes directional sector gain offset relative to boresight.
func AntennaGainDB(ov NodeOverride, sx, sy, dx, dy float64) float64 {
	base := ov.AntennaGainDBi
	if ov.BeamwidthDeg <= 0 || ov.BeamwidthDeg >= 360 {
		return base
	}
	ang := math.Atan2(dy-sy, dx-sx) * 180.0 / math.Pi
	diff := math.Abs(ang - ov.AzimuthDeg)
	for diff > 180 {
		diff = math.Abs(diff - 360)
	}
	if diff <= ov.BeamwidthDeg/2.0 {
		return base
	}
	// Smooth front-to-back rolloff up to -18 dB outside sector beamwidth.
	excess := (diff - ov.BeamwidthDeg/2.0) / (180.0 - ov.BeamwidthDeg/2.0)
	if excess > 1 {
		excess = 1
	}
	return base - 18.0*excess
}

// DeterministicShadowOffsetDB returns a reproducible Gaussian-like offset in [-2.5*sigma, +2.5*sigma]
// keyed by (sessionID, srcID, dstID) so CI heatmaps and roaming tests stay repeatable.
func DeterministicShadowOffsetDB(sigmaDB float64, sid, srcID, dstID string) float64 {
	if sigmaDB <= 0 {
		return 0
	}
	h := fnv.New64a()
	_, _ = fmt.Fprintf(h, "%s|%s|%s", sid, srcID, dstID)
	v := h.Sum64()
	// Irwin-Hall approximation of standard normal using 6 uniform 10-bit slices.
	sum := 0.0
	for i := 0; i < 6; i++ {
		sum += float64((v>>uint(i*10))&0x3FF) / 1023.0
	}
	z := (sum - 3.0) * math.Sqrt(2.0) // variance ~1
	if z > 2.5 {
		z = 2.5
	} else if z < -2.5 {
		z = -2.5
	}
	return z * sigmaDB
}

// ComputeRSSIPair computes RSSI & SNR with optional deterministic shadow fading keyed by (sid, srcID, dstID).
func ComputeRSSIPair(m Model, sid, srcID, dstID string, src, dst Pos, txIsAP bool) (rssi float64, snr float64, allowed bool) {
	rssi, snr, _ = ComputeRSSI(m, srcID, src, dst, txIsAP)
	if m.ShadowFadingSigmaDB > 0 {
		off := DeterministicShadowOffsetDB(m.ShadowFadingSigmaDB, sid, srcID, dstID)
		rssi = math.Round((rssi+off)*100) / 100
		snr = math.Round((snr+off)*100) / 100
	}
	minThr := m.MinSignalThresholdDBM
	if minThr == 0 {
		minThr = m.RxSensitivityDBM
	}
	return rssi, snr, rssi >= minThr
}

// ComputeRSSI computes exact received RSSI & SNR between src and dst under Model m.
func ComputeRSSI(m Model, srcID string, src, dst Pos, txIsAP bool) (rssi float64, snr float64, allowed bool) {
	dx := dst.X - src.X
	dy := dst.Y - src.Y
	distM := math.Hypot(dx, dy) * m.MPerPx
	if distM < 1.0 {
		distM = 1.0
	}
	tx := m.TxDBMClient
	if txIsAP {
		tx = m.TxDBMAP
	}
	width := m.ChannelWidthMHz
	if ov, ok := m.PerNodeOverrides[srcID]; ok {
		if ov.TxDBM != 0 {
			tx = ov.TxDBM
		}
		tx += AntennaGainDB(ov, src.X, src.Y, dst.X, dst.Y)
		if ov.ChannelWidthMHz > 0 {
			width = ov.ChannelWidthMHz
		}
	}
	pathLoss := m.PL0DB + 10.0*m.PathLossExpN*math.Log10(distM)
	wallLoss := WallLossDB(m.Obstacles, src.X, src.Y, dst.X, dst.Y)
	rssi = tx - pathLoss - wallLoss
	noise := EffectiveNoiseFloorDBm(m.ThermalNoiseRef20MHzDBM, width)
	snr = rssi - noise
	minThr := m.MinSignalThresholdDBM
	if minThr == 0 {
		minThr = m.RxSensitivityDBM
	}
	allowed = rssi >= minThr
	return math.Round(rssi*100) / 100, math.Round(snr*100) / 100, allowed
}

// Store manages persisted per-lab RF models, live positions, roam events, .rftrace scenarios,
// truth cache, and passive wireless IP discoveries.
type Store struct {
	mu           sync.RWMutex
	dir          string
	models       map[string]Model           // key -> Model
	positions    map[string]map[string]Pos  // sid -> nodeID -> Pos
	links        map[string][]LinkStat      // sid -> live links
	events       map[string][]Event         // sid -> event log
	truth        map[string]map[string]TruthSnapshot
	scenarios    map[string]map[string]*Scenario // sid -> id -> Scenario
	activeRec    map[string]*Scenario            // sid -> currently recording scenario
	recStartMs   map[string]int64
	lastAP       map[string]map[string]string // sid -> staID -> apID
	lastRSSI     map[string]map[string]float64
	Snoop        *snoop.Store
	OnModelPush  func(sid string, m Model)
	OnMovePush   func(sid, nid string, pos Pos)
	OnEvent      func(sid string, ev Event)
}

// NewStore creates a wireless controller state store rooted at dataDir/wireless.
func NewStore(dataDir string, snoopStore *snoop.Store) *Store {
	if dataDir == "" {
		dataDir = common.DataRoot
	}
	if snoopStore == nil {
		snoopStore = snoop.NewStore()
	}
	wdir := filepath.Join(dataDir, "wireless")
	_ = os.MkdirAll(wdir, 0o750)
	st := &Store{
		dir:        wdir,
		models:     make(map[string]Model),
		positions:  make(map[string]map[string]Pos),
		links:      make(map[string][]LinkStat),
		events:     make(map[string][]Event),
		truth:      make(map[string]map[string]TruthSnapshot),
		scenarios:  make(map[string]map[string]*Scenario),
		activeRec:  make(map[string]*Scenario),
		recStartMs: make(map[string]int64),
		lastAP:     make(map[string]map[string]string),
		lastRSSI:   make(map[string]map[string]float64),
		Snoop:      snoopStore,
	}
	if matches, err := filepath.Glob(filepath.Join(wdir, "scenario_*.rftrace.json")); err == nil {
		sort.Strings(matches)
		for _, fp := range matches {
			var sc Scenario
			if common.ReadJSONFile(fp, &sc) == nil && sc.ID != "" && sc.SessionID != "" {
				if st.scenarios[sc.SessionID] == nil {
					st.scenarios[sc.SessionID] = make(map[string]*Scenario)
				}
				cp := sc
				st.scenarios[sc.SessionID][sc.ID] = &cp
			}
		}
	}
	return st
}

func (s *Store) modelPath(key string) (string, error) {
	return common.SafeJoin(s.dir, key+".json")
}

// GetModel returns the persisted RF model for key (falls back to DefaultModel).
func (s *Store) GetModel(key string) Model {
	s.mu.RLock()
	if m, ok := s.models[key]; ok {
		s.mu.RUnlock()
		return m
	}
	s.mu.RUnlock()
	p, err := s.modelPath(key)
	if err == nil {
		var disk Model
		if err := common.ReadJSONFile(p, &disk); err == nil {
			_ = disk.Validate()
			s.mu.Lock()
			s.models[key] = disk
			s.mu.Unlock()
			return disk
		}
	}
	return DefaultModel()
}

// SetModel validates, persists (survives service restarts!), and hot-pushes the RF model.
func (s *Store) SetModel(key string, m Model) (Model, error) {
	if err := m.Validate(); err != nil {
		return Model{}, err
	}
	p, err := s.modelPath(key)
	if err != nil {
		return Model{}, err
	}
	s.mu.Lock()
	prev := s.models[key]
	m.Version = prev.Version + 1
	s.models[key] = m
	err = common.AtomicWriteJSON(p, m, 0o640)
	cb := s.OnModelPush
	s.mu.Unlock()
	if err != nil {
		return Model{}, err
	}
	s.appendEvent(key, Event{Ts: time.Now().Unix(), Type: "model_update", Extra: map[string]any{"version": m.Version, "channel_width_mhz": m.ChannelWidthMHz, "obstacles": len(m.Obstacles)}})
	if cb != nil {
		cb(key, m)
	}
	return m, nil
}

// MoveNode updates a node's position immediately (<50ms push) and evaluates hysteresis roaming.
func (s *Store) MoveNode(sid, nid string, pos Pos) {
	s.mu.Lock()
	if s.positions[sid] == nil {
		s.positions[sid] = map[string]Pos{}
	}
	s.positions[sid][nid] = pos
	cb := s.OnMovePush
	s.mu.Unlock()

	s.appendEvent(sid, Event{
		Ts:     time.Now().Unix(),
		Type:   "move",
		NodeID: nid,
		Extra:  map[string]any{"left": pos.X, "top": pos.Y},
	})
	if cb != nil {
		cb(sid, nid, pos)
	}
	s.evaluateRoaming(sid)
}

func (s *Store) evaluateRoaming(sid string) {
	m := s.GetModel(sid)
	s.mu.Lock()
	posMap := s.positions[sid]
	if len(posMap) < 2 {
		s.mu.Unlock()
		return
	}
	var aps, stas []string
	for id := range posMap {
		ov, ok := m.PerNodeOverrides[id]
		if ok && ov.Role == "ap" {
			aps = append(aps, id)
		} else {
			stas = append(stas, id)
		}
	}
	if len(aps) == 0 || len(stas) == 0 {
		s.mu.Unlock()
		return
	}
	if s.lastAP[sid] == nil {
		s.lastAP[sid] = map[string]string{}
		s.lastRSSI[sid] = map[string]float64{}
	}
	newLinks := make([]LinkStat, 0, len(stas))
	var roamEvents []Event
	now := time.Now().Unix()

	for _, sta := range stas {
		sp := posMap[sta]
		curAP := s.lastAP[sid][sta]
		curRSSI := -120.0
		bestAP := ""
		bestRSSI := -120.0
		bestSNR := 0.0
		for _, ap := range aps {
			apPos := posMap[ap]
			rssi, snr, ok := ComputeRSSIPair(m, sid, ap, sta, apPos, sp, true)
			if ap == curAP && ok {
				curRSSI = rssi
			}
			if ok && rssi > bestRSSI {
				bestRSSI = rssi
				bestSNR = snr
				bestAP = ap
			}
		}
		target := bestAP
		targetRSSI := bestRSSI
		if curAP != "" && curRSSI > -110.0 && bestAP != "" && bestAP != curAP {
			if bestRSSI-curRSSI < m.HysteresisDB {
				target = curAP
				targetRSSI = curRSSI
			}
		}
		if target != curAP {
			if curAP != "" && target == "" {
				roamEvents = append(roamEvents, Event{Ts: now, Type: "range_deauth", NodeID: sta, FromAP: curAP, RSSIDBM: curRSSI})
			} else if curAP != "" && target != "" {
				roamEvents = append(roamEvents, Event{Ts: now, Type: "reassoc", NodeID: sta, FromAP: curAP, ToAP: target, RSSIDBM: targetRSSI})
				roamEvents = append(roamEvents, Event{Ts: now, Type: "4way_ok", NodeID: sta, ToAP: target, RSSIDBM: targetRSSI})
			} else if target != "" {
				roamEvents = append(roamEvents, Event{Ts: now, Type: "assoc", NodeID: sta, ToAP: target, RSSIDBM: targetRSSI})
			}
			s.lastAP[sid][sta] = target
			s.lastRSSI[sid][sta] = targetRSSI
		}
		if target != "" {
			truthVerified, div := false, false
			if ts, ok := s.truth[sid][sta]; ok {
				truthVerified = true
				div = !ts.Authorized
			}
			newLinks = append(newLinks, LinkStat{
				APID:           target,
				STAID:          sta,
				Band:           m.Band,
				WidthMHz:       m.ChannelWidthMHz,
				RSSIDLDBM:      targetRSSI,
				SNRDB:          bestSNR,
				AuthState:      "AUTHORIZED",
				LastSeenTs:     now,
				TruthVerified:  truthVerified,
				DivergenceFlag: div,
			})
		}
	}
	s.links[sid] = newLinks
	s.mu.Unlock()
	for _, ev := range roamEvents {
		s.appendEvent(sid, ev)
	}
}

func (s *Store) appendEvent(sid string, ev Event) {
	s.mu.Lock()
	arr := append(s.events[sid], ev)
	if len(arr) > 2000 {
		arr = arr[len(arr)-2000:]
	}
	s.events[sid] = arr
	if rec := s.activeRec[sid]; rec != nil {
		cp := ev
		cp.OffsetMs = time.Now().UnixMilli() - s.recStartMs[sid]
		rec.Events = append(rec.Events, cp)
		rec.DurationMs = cp.OffsetMs
	}
	cb := s.OnEvent
	s.mu.Unlock()
	if cb != nil {
		cb(sid, ev)
	}
}

// ListLinks returns live frame-derived AP<->STA links for sid.
func (s *Store) ListLinks(sid string) []LinkStat {
	s.mu.RLock()
	defer s.mu.RUnlock()
	if len(s.links[sid]) == 0 {
		return []LinkStat{}
	}
	return append([]LinkStat(nil), s.links[sid]...)
}

// ListEvents returns roam/auth/deauth events for sid.
func (s *Store) ListEvents(sid string) []Event {
	s.mu.RLock()
	defer s.mu.RUnlock()
	if len(s.events[sid]) == 0 {
		return []Event{}
	}
	return append([]Event(nil), s.events[sid]...)
}

// SetTruth stores a pnet-wifi-truth reading and flags model-vs-actual divergence.
func (s *Store) SetTruth(sid string, snap TruthSnapshot) {
	snap.CheckedAtTs = time.Now().Unix()
	s.mu.Lock()
	if s.truth[sid] == nil {
		s.truth[sid] = map[string]TruthSnapshot{}
	}
	s.truth[sid][snap.NodeID] = snap
	for i := range s.links[sid] {
		if s.links[sid][i].STAID == snap.NodeID {
			s.links[sid][i].TruthVerified = true
			s.links[sid][i].DivergenceFlag = !snap.Authorized
		}
	}
	s.mu.Unlock()
}

// GetTruth returns cached truth snapshots for a session (or one node if nid != "").
func (s *Store) GetTruth(sid, nid string) []TruthSnapshot {
	s.mu.RLock()
	defer s.mu.RUnlock()
	m := s.truth[sid]
	if nid != "" {
		if snap, ok := m[nid]; ok {
			return []TruthSnapshot{snap}
		}
		return []TruthSnapshot{}
	}
	out := make([]TruthSnapshot, 0, len(m))
	for _, snap := range m {
		out = append(out, snap)
	}
	return out
}

// ComputeHeatmap generates an RSSI/SNR/best-AP coverage grid respecting walls, antennas & channel width.
func (s *Store) ComputeHeatmap(sid string, width, height, step float64) []HeatmapCell {
	if width <= 0 {
		width = 1000
	}
	if height <= 0 {
		height = 600
	}
	if step < 10 {
		step = 40
	}
	m := s.GetModel(sid)
	s.mu.RLock()
	posMap := s.positions[sid]
	aps := map[string]Pos{}
	for id, p := range posMap {
		if ov, ok := m.PerNodeOverrides[id]; ok && ov.Role == "ap" {
			aps[id] = p
		}
	}
	s.mu.RUnlock()
	if len(aps) == 0 {
		return []HeatmapCell{}
	}
	apIDs := make([]string, 0, len(aps))
	for id := range aps {
		apIDs = append(apIDs, id)
	}
	sort.Strings(apIDs)
	cells := []HeatmapCell{}
	for y := 0.0; y <= height; y += step {
		for x := 0.0; x <= width; x += step {
			bestAP := ""
			bestRSSI := -120.0
			bestSNR := -25.0
			for _, id := range apIDs {
				cellKey := fmt.Sprintf("%.0f,%.0f", x, y)
				rssi, snr, ok := ComputeRSSIPair(m, sid, id, cellKey, aps[id], Pos{X: x, Y: y}, true)
				if rssi > bestRSSI {
					bestRSSI = rssi
					bestSNR = snr
					if ok {
						bestAP = id
					}
				}
			}
			cells = append(cells, HeatmapCell{X: x, Y: y, BestAP: bestAP, RSSI: bestRSSI, SNR: bestSNR})
		}
	}
	return cells
}

// --- Deterministic .rftrace Scenario Record / Replay ---

func (s *Store) StartRecording(sid, name string) *Scenario {
	sc := &Scenario{
		ID:        "rf_" + common.RandomHex(6),
		Name:      name,
		SessionID: sid,
		CreatedAt: time.Now().Unix(),
		InitialRF: s.GetModel(sid),
		Events:    []Event{},
	}
	s.mu.Lock()
	s.activeRec[sid] = sc
	s.recStartMs[sid] = time.Now().UnixMilli()
	s.mu.Unlock()
	return sc
}

func (s *Store) StopRecording(sid string) (*Scenario, error) {
	s.mu.Lock()
	sc := s.activeRec[sid]
	delete(s.activeRec, sid)
	delete(s.recStartMs, sid)
	if sc == nil {
		s.mu.Unlock()
		return nil, errors.New("no active scenario recording for session")
	}
	if s.scenarios[sid] == nil {
		s.scenarios[sid] = map[string]*Scenario{}
	}
	s.scenarios[sid][sc.ID] = sc
	s.mu.Unlock()
	fp, err := common.SafeJoin(s.dir, fmt.Sprintf("scenario_%s_%s.rftrace.json", sid, sc.ID))
	if err == nil {
		_ = common.AtomicWriteJSON(fp, sc, 0o640)
	}
	return sc, nil
}

func (s *Store) ListScenarios(sid string) []*Scenario {
	s.mu.RLock()
	defer s.mu.RUnlock()
	m := s.scenarios[sid]
	out := make([]*Scenario, 0, len(m))
	for _, sc := range m {
		out = append(out, sc)
	}
	return out
}

func (s *Store) ReplayScenario(sid, scenarioID string, speed float64) error {
	if speed <= 0 {
		speed = 1.0
	}
	s.mu.RLock()
	sc := s.scenarios[sid][scenarioID]
	s.mu.RUnlock()
	if sc == nil {
		return os.ErrNotExist
	}
	if _, err := s.SetModel(sid, sc.InitialRF); err != nil {
		return err
	}
	var prevOffset int64
	for _, ev := range sc.Events {
		deltaMs := ev.OffsetMs - prevOffset
		if deltaMs > 0 {
			sleepDur := time.Duration(float64(deltaMs)/speed) * time.Millisecond
			if sleepDur > 10*time.Second {
				sleepDur = 10 * time.Second
			}
			if sleepDur > 0 {
				time.Sleep(sleepDur)
			}
		}
		if ev.OffsetMs > prevOffset {
			prevOffset = ev.OffsetMs
		}
		switch ev.Type {
		case "move":
			if ev.Extra != nil {
				x, _ := ev.Extra["left"].(float64)
				y, _ := ev.Extra["top"].(float64)
				s.MoveNode(sid, ev.NodeID, Pos{X: x, Y: y})
			}
		case "wall_update":
			if ev.Extra != nil {
				cur := s.GetModel(sid)
				updated := false
				if rawObs, ok := ev.Extra["obstacles"]; ok {
					if b, err := json.Marshal(rawObs); err == nil {
						var obs []Obstacle
						if json.Unmarshal(b, &obs) == nil {
							cur.Obstacles = obs
							updated = true
						}
					}
				} else if rawOb, ok := ev.Extra["obstacle"]; ok {
					if b, err := json.Marshal(rawOb); err == nil {
						var ob Obstacle
						if json.Unmarshal(b, &ob) == nil && ob.ID != "" {
							replaced := false
							for i := range cur.Obstacles {
								if cur.Obstacles[i].ID == ob.ID {
									cur.Obstacles[i] = ob
									replaced = true
									break
								}
							}
							if !replaced {
								cur.Obstacles = append(cur.Obstacles, ob)
							}
							updated = true
						}
					}
				}
				if updated {
					_, _ = s.SetModel(sid, cur)
					s.evaluateRoaming(sid)
				}
			}
		case "model_update":
			if ev.Extra != nil {
				if rawM, ok := ev.Extra["model"]; ok {
					if b, err := json.Marshal(rawM); err == nil {
						var m Model
						if json.Unmarshal(b, &m) == nil {
							_, _ = s.SetModel(sid, m)
							s.evaluateRoaming(sid)
						}
					}
				} else if cw, ok := ev.Extra["channel_width_mhz"].(float64); ok && cw > 0 {
					cur := s.GetModel(sid)
					cur.ChannelWidthMHz = int(cw)
					_, _ = s.SetModel(sid, cur)
					s.evaluateRoaming(sid)
				}
			}
		}
	}
	return nil
}
