package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/auth"
	"eve-pnet/internal/common"
)

var (
	watchIDRe    = regexp.MustCompile(`^[0-9]{1,6}_[0-9]{1,6}$`)
	chronyOffRe  = regexp.MustCompile(`System time\s*:\s*([0-9.]+)\s+seconds\s+(fast|slow)`)
	chronyRMSRe  = regexp.MustCompile(`RMS offset\s*:\s*([0-9.]+)\s+seconds`)
	watchDirPath = "/dev/shm/pnet-watch"
	chronyCache  struct {
		mu       sync.Mutex
		at       time.Time
		offsetMs *float64
		rmsMs    *float64
	}
	recManager = &watchRecManager{
		sessions: make(map[string]*watchRecSession),
	}
)

const (
	watchRecMaxEventsDefault = 5000
	watchRecMaxSecDefault    = 60
	watchRecMaxBytes         = 16 << 20
)

type watchConfFile struct {
	WatchID    string `json:"watch_id"`
	Interfaces []string `json:"interfaces"`
	Filters    []struct {
		ID   string `json:"id"`
		Expr string `json:"expr"`
	} `json:"filters"`
}

type watchLinkNode struct {
	NodeID int    `json:"node_id"`
	Name   string `json:"name"`
	Iface  string `json:"iface"`
}

type watchLinkMeta struct {
	Key       string        `json:"key"`
	Tap       string        `json:"tap"`
	NetworkID int           `json:"network_id"`
	Flip      bool          `json:"flip"`
	Src       watchLinkNode `json:"src"`
	Dst       watchLinkNode `json:"dst"`
}

type watchRecEvent struct {
	Seq        int            `json:"seq"`
	TsNs       int64          `json:"ts_ns"`
	Tap        string         `json:"tap"`
	Dir        string         `json:"dir"`
	NetworkID  int            `json:"network_id"`
	LastDevice string         `json:"last_device"`
	AtDevice   string         `json:"at_device"`
	SrcIface   string         `json:"src_iface"`
	DstIface   string         `json:"dst_iface"`
	Proto      string         `json:"proto"`
	Kind       string         `json:"kind"`
	Info       string         `json:"info"`
	VLAN       string         `json:"vlan"`
	SrcIP      string         `json:"src_ip"`
	DstIP      string         `json:"dst_ip"`
	Fields     map[string]any `json:"fields"`
	raw        []byte         // unexported wire frame (<=400B, memory-only while recorded) for .pcap export
	wirelen    int
}

type watchRecSession struct {
	mu            sync.Mutex
	watchID       string
	recID         string
	active        bool
	startedAt     time.Time
	maxEvents     int
	maxSec        int
	clockOffsetMs *float64
	clockRMSMs    *float64
	events        []watchRecEvent
	nextSeq       int
	dropped       int
	truncated     bool
	lastError     string
	seen          map[string]struct{}
	seenOrder     []string
	cancel        context.CancelFunc
	wg            sync.WaitGroup
}

type watchRecManager struct {
	mu       sync.Mutex
	sessions map[string]*watchRecSession
}

func (s *watchRecSession) appendWireFrame(iface string, lk watchLinkMeta, dir string, pkt []byte, wirelen, vlan int, tsNs int64) {
	dec := decodeWirePacket(pkt, wirelen, vlan)
	smac, _ := dec.Fields["src_mac"].(string)
	dmac, _ := dec.Fields["dst_mac"].(string)
	dedupKey := fmt.Sprintf("%s|%d|%d|%s|%s|%s", iface, tsNs, wirelen, dir, smac, dmac)

	srcName := lk.Src.Name
	if srcName == "" {
		srcName = iface
	}
	dstName := lk.Dst.Name
	if dstName == "" {
		dstName = "Net"
	}
	lastDev, atDev := srcName, dstName
	if dir == "in" {
		lastDev, atDev = dstName, srcName
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	if !s.active {
		return
	}
	if _, dup := s.seen[dedupKey]; dup {
		return
	}
	s.seen[dedupKey] = struct{}{}
	s.seenOrder = append(s.seenOrder, dedupKey)
	if len(s.seenOrder) > 512 {
		delete(s.seen, s.seenOrder[0])
		s.seenOrder = s.seenOrder[1:]
	}
	if len(s.events) >= s.maxEvents {
		// Ring overwrite keeping newest events cleanly bounded
		copy(s.events, s.events[1:])
		s.events = s.events[:s.maxEvents-1]
		s.dropped++
		s.truncated = true
	}
	s.events = append(s.events, watchRecEvent{
		Seq:        s.nextSeq,
		TsNs:       tsNs,
		Tap:        iface,
		Dir:        dir,
		NetworkID:  lk.NetworkID,
		LastDevice: lastDev,
		AtDevice:   atDev,
		SrcIface:   lk.Src.Iface,
		DstIface:   lk.Dst.Iface,
		Proto:      dec.Proto,
		Kind:       dec.Kind,
		Info:       dec.Info,
		VLAN:       dec.VLAN,
		SrcIP:      dec.SrcIP,
		DstIP:      dec.DstIP,
		Fields:     dec.Fields,
		raw:        pkt,
		wirelen:    wirelen,
	})
	s.nextSeq++
}

func (s *watchRecSession) stop() {
	s.mu.Lock()
	if !s.active {
		s.mu.Unlock()
		return
	}
	s.active = false
	cancel := s.cancel
	s.mu.Unlock()
	if cancel != nil {
		cancel()
	}
	s.wg.Wait()
}

func (s *watchRecSession) snapshot(since int) map[string]any {
	s.mu.Lock()
	defer s.mu.Unlock()
	evs := s.events
	incremental := false
	if since >= 0 {
		out := make([]watchRecEvent, 0, len(evs))
		for _, ev := range evs {
			if ev.Seq > since {
				out = append(out, ev)
			}
		}
		evs = out
		incremental = true
	} else {
		cp := make([]watchRecEvent, len(evs))
		copy(cp, evs)
		evs = cp
	}
	res := map[string]any{
		"watch_id":        s.watchID,
		"rec_id":          s.recID,
		"active":          s.active,
		"started_at":      s.startedAt.Unix(),
		"updated_at":      time.Now().Unix(),
		"event_count":     len(s.events),
		"next_seq":        s.nextSeq,
		"dropped":         s.dropped,
		"truncated":       s.truncated,
		"max_events":      s.maxEvents,
		"max_sec":         s.maxSec,
		"clock_offset_ms": s.clockOffsetMs,
		"clock_rms_ms":    s.clockRMSMs,
		"events":          evs,
	}
	if incremental {
		res["incremental"] = true
	}
	return res
}

func readChronyOffset(ctx context.Context) (*float64, *float64) {
	chronyCache.mu.Lock()
	if time.Since(chronyCache.at) < 15*time.Second && chronyCache.at.Year() > 2000 {
		off, rms := chronyCache.offsetMs, chronyCache.rmsMs
		chronyCache.mu.Unlock()
		return off, rms
	}
	chronyCache.mu.Unlock()

	cctx, cancel := context.WithTimeout(ctx, 1500*time.Millisecond)
	defer cancel()
	out, err := exec.CommandContext(cctx, "chronyc", "tracking").Output()
	if err != nil {
		return nil, nil
	}
	off, rms := parseChronyTracking(string(out))
	chronyCache.mu.Lock()
	chronyCache.at = time.Now()
	chronyCache.offsetMs = off
	chronyCache.rmsMs = rms
	chronyCache.mu.Unlock()
	return off, rms
}

func parseChronyTracking(raw string) (*float64, *float64) {
	var off, rms *float64
	if m := chronyOffRe.FindStringSubmatch(raw); len(m) == 3 {
		if v, err := strconv.ParseFloat(m[1], 64); err == nil {
			ms := v * 1000.0
			if m[2] == "slow" {
				ms = -ms
			}
			off = &ms
		}
	}
	if m := chronyRMSRe.FindStringSubmatch(raw); len(m) == 2 {
		if v, err := strconv.ParseFloat(m[1], 64); err == nil {
			ms := v * 1000.0
			rms = &ms
		}
	}
	return off, rms
}

func resolveWatchIDAllowed(u *auth.UserInfo, sess *auth.LabSession, rawID string) (string, error) {
	wid := strings.TrimSpace(rawID)
	if wid == "" {
		// Auto-detect active watch owned by caller (works across F5 reloads & Go execd linkwatch!)
		auto := autoDetectWatchID(watchDirPath, u, sess)
		if auto == "" {
			return "", errors.New("no active Network Watcher session found (click Start first)")
		}
		return auto, nil
	}
	if !watchIDRe.MatchString(wid) {
		return "", errors.New("invalid watch_id format")
	}
	if auth.IsAdmin(u) {
		return wid, nil
	}
	parts := strings.SplitN(wid, "_", 2)
	if len(parts) == 2 {
		if sess != nil && sess.Session > 0 && parts[1] == strconv.Itoa(sess.Session) {
			return wid, nil
		}
		if u != nil && u.Pod > 0 && parts[0] == strconv.Itoa(u.Pod) {
			return wid, nil
		}
	}
	return "", errors.New("watch_id does not belong to current lab session")
}

func autoDetectWatchID(dir string, u *auth.UserInfo, sess *auth.LabSession) string {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return ""
	}
	type cand struct {
		id    string
		score int
		mtime time.Time
	}
	var cands []cand
	wantPod := ""
	wantSess := ""
	if u != nil && u.Pod > 0 {
		wantPod = strconv.Itoa(u.Pod)
	}
	if sess != nil && sess.Session > 0 {
		wantSess = strconv.Itoa(sess.Session)
	}
	for _, e := range entries {
		nm := e.Name()
		if !strings.HasSuffix(nm, ".json") || strings.HasSuffix(nm, ".conf.json") || strings.HasSuffix(nm, ".links.json") || strings.HasSuffix(nm, ".hosts.json") || strings.HasSuffix(nm, ".rawfilters.json") || strings.HasSuffix(nm, ".events.json") {
			continue
		}
		id := strings.TrimSuffix(nm, ".json")
		if !watchIDRe.MatchString(id) {
			continue
		}
		parts := strings.SplitN(id, "_", 2)
		score := 0
		if wantPod != "" && wantSess != "" && parts[0] == wantPod && parts[1] == wantSess {
			score = 3
		} else if wantSess != "" && parts[1] == wantSess {
			score = 2
		} else if wantPod != "" && parts[0] == wantPod {
			score = 1
		} else if !auth.IsAdmin(u) {
			continue
		}
		fi, err := e.Info()
		if err != nil {
			continue
		}
		cands = append(cands, cand{id: id, score: score, mtime: fi.ModTime()})
	}
	if len(cands) == 0 {
		return ""
	}
	sort.Slice(cands, func(i, j int) bool {
		if cands[i].score != cands[j].score {
			return cands[i].score > cands[j].score
		}
		return cands[i].mtime.After(cands[j].mtime)
	})
	return cands[0].id
}

func safeWatchPath(baseDir, watchID, suffix string) (string, error) {
	if !watchIDRe.MatchString(watchID) {
		return "", errors.New("invalid watch_id")
	}
	cleanDir := filepath.Clean(baseDir)
	p := filepath.Join(cleanDir, watchID+suffix)
	if filepath.Dir(p) != cleanDir {
		return "", errors.New("path escapes watch dir")
	}
	if fi, err := os.Lstat(p); err == nil {
		if fi.Mode()&os.ModeSymlink != 0 || !fi.Mode().IsRegular() {
			return "", errors.New("refusing non-regular watch file")
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	return p, nil
}

func loadWatchConfAndLinks(wid string) (watchConfFile, map[string]watchLinkMeta, error) {
	var conf watchConfFile
	links := make(map[string]watchLinkMeta)
	confPath, err := safeWatchPath(watchDirPath, wid, ".conf.json")
	if err != nil {
		return conf, links, err
	}
	cb, err := os.ReadFile(confPath)
	if err != nil {
		return conf, links, err
	}
	if err := json.Unmarshal(cb, &conf); err != nil {
		return conf, links, err
	}
	linksPath, err := safeWatchPath(watchDirPath, wid, ".links.json")
	if err == nil {
		if lb, lerr := os.ReadFile(linksPath); lerr == nil {
			var arr []watchLinkMeta
			if json.Unmarshal(lb, &arr) == nil {
				for _, lk := range arr {
					if lk.Tap != "" {
						links[lk.Tap] = lk
					}
				}
			}
		}
	}
	return conf, links, nil
}

func atomicWriteJSONFile(path string, v any, mode os.FileMode) error {
	data, err := json.Marshal(v)
	if err != nil {
		return err
	}
	tmp := fmt.Sprintf("%s.tmp.%d.%d", path, os.Getpid(), time.Now().UnixNano())
	if err := os.WriteFile(tmp, data, mode); err != nil {
		return err
	}
	_ = os.Chmod(tmp, mode)
	if err := os.Rename(tmp, path); err != nil {
		_ = os.Remove(tmp)
		return err
	}
	return nil
}

func readWatchEventsJSON(eventsPath string, sinceSeq int) (map[string]any, error) {
	fi, err := os.Lstat(eventsPath)
	if err != nil {
		return nil, err
	}
	if fi.Mode()&os.ModeSymlink != 0 || !fi.Mode().IsRegular() {
		return nil, errors.New("refusing non-regular events file")
	}
	if fi.Size() > watchRecMaxBytes {
		return nil, errors.New("events file exceeds safety cap")
	}
	f, err := os.Open(eventsPath)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, watchRecMaxBytes+1))
	if err != nil {
		return nil, err
	}
	var payload map[string]any
	if err := json.Unmarshal(raw, &payload); err != nil {
		return nil, err
	}
	if sinceSeq >= 0 {
		if evs, ok := payload["events"].([]any); ok {
			filtered := make([]any, 0, len(evs))
			for _, item := range evs {
				if m, ok := item.(map[string]any); ok {
					if seqF, ok := m["seq"].(float64); ok && int(seqF) > sinceSeq {
						filtered = append(filtered, item)
					}
				}
			}
			payload["events"] = filtered
			payload["incremental"] = true
		}
	}
	return payload, nil
}

func buildCombinedBPF(conf watchConfFile) ([]recSockFilter, error) {
	if len(conf.Filters) == 0 {
		return nil, nil
	}
	var parts []string
	for _, f := range conf.Filters {
		e := strings.TrimSpace(f.Expr)
		if e != "" {
			for _, tok := range strings.Fields(e) {
				if strings.HasPrefix(tok, "-") {
					return nil, fmt.Errorf("filter expression cannot contain CLI flags (%q)", tok)
				}
			}
			parts = append(parts, "("+e+")")
		}
	}
	if len(parts) == 0 {
		return nil, nil
	}
	expr := strings.Join(parts, " or ")
	bpf, err := compileTcpdumpBPF(expr)
	if err != nil {
		return nil, err
	}
	return bpf, nil
}

func (s *server) handleWatchRecordStart(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	u, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	var req struct {
		WatchID   string `json:"watch_id"`
		MaxEvents int    `json:"max_events"`
		MaxSec    int    `json:"max_sec"`
	}
	if err := common.DecodeJSONBodyLimit(w, r, 4<<10, &req); err != nil && !errors.Is(err, io.EOF) {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	wid, err := resolveWatchIDAllowed(u, sess, req.WatchID)
	if err != nil {
		common.WriteErr(w, http.StatusNotFound, err.Error())
		return
	}
	conf, links, err := loadWatchConfAndLinks(wid)
	if err != nil {
		common.WriteErr(w, http.StatusNotFound, "no active Network Watcher session config (click Start first)")
		return
	}
	if len(conf.Interfaces) == 0 {
		common.WriteErr(w, http.StatusBadRequest, "no watched interfaces in active session")
		return
	}
	maxEv := req.MaxEvents
	if maxEv <= 0 || maxEv > watchRecMaxEventsDefault {
		maxEv = watchRecMaxEventsDefault
	}
	if maxEv < 10 {
		maxEv = 10
	}
	maxSec := req.MaxSec
	if maxSec <= 0 || maxSec > watchRecMaxSecDefault {
		maxSec = watchRecMaxSecDefault
	}
	offMs, rmsMs := readChronyOffset(r.Context())

	// Stop any prior recording on this watch_id cleanly
	recManager.mu.Lock()
	prev := recManager.sessions[wid]
	recManager.mu.Unlock()
	if prev != nil {
		prev.stop()
	}

	ctx, cancel := context.WithTimeout(context.Background(), time.Duration(maxSec)*time.Second)
	rs := &watchRecSession{
		watchID:       wid,
		recID:         strconv.FormatInt(time.Now().UnixNano(), 10),
		active:        true,
		startedAt:     time.Now(),
		maxEvents:     maxEv,
		maxSec:        maxSec,
		clockOffsetMs: offMs,
		clockRMSMs:    rmsMs,
		events:        make([]watchRecEvent, 0, 256),
		seen:          make(map[string]struct{}, 256),
		cancel:        cancel,
	}
	bpf, berr := buildCombinedBPF(conf)
	if berr != nil {
		cancel()
		common.WriteErr(w, http.StatusBadRequest, "invalid capture filter: "+berr.Error())
		return
	}

	for _, iface := range conf.Interfaces {
		lk := links[iface]
		if lk.Tap == "" {
			lk.Tap = iface
		}
		rs.wg.Add(1)
		go func(ifc string, meta watchLinkMeta) {
			defer rs.wg.Done()
			runTapCaptureLoop(ctx, rs, ifc, meta, bpf)
		}(iface, lk)
	}
	// Auto-mark inactive once maxSec deadline fires
	go func(sRef *watchRecSession, c context.Context) {
		<-c.Done()
		sRef.mu.Lock()
		if sRef.active {
			sRef.active = false
			sRef.truncated = true
		}
		sRef.mu.Unlock()
	}(rs, ctx)

	recManager.mu.Lock()
	recManager.sessions[wid] = rs
	recManager.mu.Unlock()

	common.WriteOK(w, "recording started", map[string]any{
		"watch_id":        wid,
		"rec_id":          rs.recID,
		"active":          true,
		"max_events":      maxEv,
		"max_sec":         maxSec,
		"interfaces":      len(conf.Interfaces),
		"clock_offset_ms": offMs,
		"clock_rms_ms":    rmsMs,
	})
}

func (s *server) handleWatchRecordStop(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		common.WriteErr(w, http.StatusMethodNotAllowed, "POST required")
		return
	}
	u, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	var req struct {
		WatchID string `json:"watch_id"`
	}
	if err := common.DecodeJSONBodyLimit(w, r, 4<<10, &req); err != nil && !errors.Is(err, io.EOF) {
		common.WriteErr(w, http.StatusBadRequest, "invalid request body")
		return
	}
	wid, err := resolveWatchIDAllowed(u, sess, req.WatchID)
	if err != nil {
		common.WriteOK(w, "recording stopped", map[string]any{"active": false, "event_count": 0})
		return
	}
	recManager.mu.Lock()
	rs := recManager.sessions[wid]
	recManager.mu.Unlock()
	if rs == nil {
		common.WriteOK(w, "recording stopped", map[string]any{"watch_id": wid, "active": false, "event_count": 0, "dropped": 0, "truncated": false})
		return
	}
	rs.stop()
	snap := rs.snapshot(-1)
	common.WriteOK(w, "recording stopped", map[string]any{
		"watch_id":    wid,
		"active":      false,
		"rec_id":      snap["rec_id"],
		"event_count": snap["event_count"],
		"dropped":     snap["dropped"],
		"truncated":   snap["truncated"],
	})
}

func (s *server) handleWatchRecordEvents(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		common.WriteErr(w, http.StatusMethodNotAllowed, "GET required")
		return
	}
	u, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	wid, err := resolveWatchIDAllowed(u, sess, r.URL.Query().Get("watch_id"))
	if err != nil {
		common.WriteErr(w, http.StatusNotFound, err.Error())
		return
	}
	since := -1
	if sRaw := strings.TrimSpace(r.URL.Query().Get("since")); sRaw != "" {
		if v, err := strconv.Atoi(sRaw); err == nil && v >= -1 {
			since = v
		}
	}
	recManager.mu.Lock()
	rs := recManager.sessions[wid]
	recManager.mu.Unlock()
	if rs != nil {
		common.WriteOK(w, "recorded events", rs.snapshot(since))
		return
	}
	// Fallback: check active 8.4.7 pnetlab-linkwatchd.py <watch_id>.events.json if present
	eventsPath, err := safeWatchPath(watchDirPath, wid, ".events.json")
	if err == nil {
		if payload, rerr := readWatchEventsJSON(eventsPath, since); rerr == nil {
			common.WriteOK(w, "recorded events", payload)
			return
		}
	}
	common.WriteOK(w, "no recorded events yet", map[string]any{
		"watch_id":    wid,
		"active":      false,
		"event_count": 0,
		"dropped":     0,
		"truncated":   false,
		"events":      []any{},
	})
}

func buildPCAPBytes(events []watchRecEvent, seqFilter map[int]bool) []byte {
	// Classic libpcap v2.4 little-endian global header (magic d4c3b2a1, Ethernet DLT=1)
	out := make([]byte, 0, 24+len(events)*128)
	gh := make([]byte, 24)
	gh[0], gh[1], gh[2], gh[3] = 0xd4, 0xc3, 0xb2, 0xa1
	gh[4], gh[5] = 2, 0 // version major 2
	gh[6], gh[7] = 4, 0 // version minor 4
	// snaplen 65535 (LE)
	gh[16], gh[17], gh[18], gh[19] = 0xff, 0xff, 0x00, 0x00
	// linktype Ethernet = 1 (LE)
	gh[20] = 1
	out = append(out, gh...)

	putU32 := func(dst []byte, v uint32) {
		dst[0] = byte(v)
		dst[1] = byte(v >> 8)
		dst[2] = byte(v >> 16)
		dst[3] = byte(v >> 24)
	}
	for _, ev := range events {
		if len(seqFilter) > 0 && !seqFilter[ev.Seq] {
			continue
		}
		if len(ev.raw) == 0 {
			continue
		}
		origLen := ev.wirelen
		if origLen < len(ev.raw) {
			origLen = len(ev.raw)
		}
		sec := uint32(ev.TsNs / 1_000_000_000)
		usec := uint32((ev.TsNs % 1_000_000_000) / 1000)
		ph := make([]byte, 16)
		putU32(ph[0:4], sec)
		putU32(ph[4:8], usec)
		putU32(ph[8:12], uint32(len(ev.raw)))
		putU32(ph[12:16], uint32(origLen))
		out = append(out, ph...)
		out = append(out, ev.raw...)
	}
	return out
}

func (s *server) handleWatchRecordPCAP(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		common.WriteErr(w, http.StatusMethodNotAllowed, "GET required")
		return
	}
	u, sess, ok := s.requireUnlockedLabEdit(w, r, true)
	if !ok {
		return
	}
	wid, err := resolveWatchIDAllowed(u, sess, r.URL.Query().Get("watch_id"))
	if err != nil {
		common.WriteErr(w, http.StatusNotFound, err.Error())
		return
	}
	recManager.mu.Lock()
	rs := recManager.sessions[wid]
	recManager.mu.Unlock()
	if rs == nil {
		common.WriteErr(w, http.StatusNotFound, "no recorded trace found for this watch_id")
		return
	}
	var filter map[int]bool
	if rawSeqs := strings.TrimSpace(r.URL.Query().Get("seqs")); rawSeqs != "" {
		filter = make(map[int]bool)
		for _, tok := range strings.Split(rawSeqs, ",") {
			if v, perr := strconv.Atoi(strings.TrimSpace(tok)); perr == nil && v >= 0 {
				filter[v] = true
			}
		}
	}
	rs.mu.Lock()
	cp := make([]watchRecEvent, len(rs.events))
	copy(cp, rs.events)
	rs.mu.Unlock()
	pcap := buildPCAPBytes(cp, filter)
	fname := fmt.Sprintf("pnetlab-%s.pcap", wid)
	if len(filter) == 1 {
		for k := range filter {
			fname = fmt.Sprintf("pnetlab-%s-pkt%d.pcap", wid, k)
		}
	}
	w.Header().Set("Content-Type", "application/vnd.tcpdump.pcap")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="%s"`, fname))
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(pcap)
}
