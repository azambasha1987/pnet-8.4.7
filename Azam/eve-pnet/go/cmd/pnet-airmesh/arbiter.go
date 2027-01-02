package main

import (
	"context"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"hash/crc32"
	"io"
	"log"
	"math"
	"math/rand"
	"net"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/wirelessctl"
)

const (
	arbiterScanInterval = time.Second
	arbiterPosStale     = 30 * time.Second
	arbiterPosMaxBytes  = 1 << 20
	arbiterSendQueueMax = 2 << 20
	hwsimHdrLen         = 20
	hwsimAttrFrame      = 3
	hwsimAttrSignal     = 6
	hwsimAttrsMax       = 64
	hwsimMsgMax         = 65536
	nlaTypeMask         = 0x3FFF
	pcapMagic           = 0xA1B2C3D4
	dltIEEE80211        = 105
)

type arbiterConfig struct {
	RunGlob    string
	PosDir     string
	GuardName  string
	RFTier     int
	PingMode   string
	HostID     int
	CaptureMax int64
}

func loadArbiterConfig(hostID int) arbiterConfig {
	runGlob := strings.TrimSpace(os.Getenv("AIRHANDLER_RUN_GLOB"))
	if runGlob == "" {
		runGlob = "/opt/unetlab/tmp/*/*/airduct.sock"
	}
	posDir := strings.TrimSpace(os.Getenv("AIRHANDLER_POS_DIR"))
	if posDir == "" {
		base := strings.TrimRight(strings.SplitN(runGlob, "*", 2)[0], "/")
		if base == "" {
			base = "/opt/unetlab/tmp"
		}
		posDir = base
	}
	guard := strings.TrimSpace(os.Getenv("AIRHANDLER_GUARD"))
	if guard == "" {
		guard = "pnet-airhandler"
	}
	rfTier := 1
	if v := strings.ToLower(strings.TrimSpace(os.Getenv("AIRHANDLER_RF"))); v != "" {
		if v == "off" || v == "0" {
			rfTier = 0
		} else if n, err := strconv.Atoi(v); err == nil && n <= 0 {
			rfTier = 0
		}
	}
	pingMode := strings.ToLower(strings.TrimSpace(os.Getenv("AIRHANDLER_PING")))
	if pingMode == "" {
		pingMode = "string"
	}
	capMax := int64(256 << 20)
	if n, err := strconv.ParseInt(strings.TrimSpace(os.Getenv("AIRHANDLER_CAPTURE_MAX")), 10, 64); err == nil && n > 0 {
		capMax = n
	}
	return arbiterConfig{
		RunGlob:    runGlob,
		PosDir:     posDir,
		GuardName:  guard,
		RFTier:     rfTier,
		PingMode:   pingMode,
		HostID:     hostID,
		CaptureMax: capMax,
	}
}

func arbiterGlobs(runGlob string) []string {
	out := []string{runGlob}
	dir, base := filepath.Split(runGlob)
	if base == "airduct.sock" {
		out = append(out, filepath.Join(dir, "airduct.control.sock"), filepath.Join(dir, "airduct.data.sock"))
	}
	return out
}

func parseRunPath(p string) (session, node, kind string, ok bool) {
	base := filepath.Base(p)
	switch base {
	case "airduct.sock":
		kind = "single"
	case "airduct.control.sock":
		kind = "control"
	case "airduct.data.sock":
		kind = "data"
	default:
		return "", "", "", false
	}
	nodeDir := filepath.Dir(p)
	sessDir := filepath.Dir(nodeDir)
	node = filepath.Base(nodeDir)
	session = filepath.Base(sessDir)
	if node == "" || node == "." || session == "" || session == "." {
		return "", "", "", false
	}
	return session, node, kind, true
}

// allocParityMACs matches airhandler.py's crc32("session/node") when hostID == 0,
// and uses globally collision-free AllocMACBlock when hostID > 0 (multi-host cluster).
func allocParityMACs(hostID int, session, node string, count int) []string {
	if count < 1 {
		count = 1
	}
	if count > 64 {
		count = 64
	}
	if hostID > 0 {
		sid, _ := strconv.Atoi(session)
		nid, _ := strconv.Atoi(node)
		return AllocMACBlock(hostID, sid, nid, count)
	}
	base := crc32.ChecksumIEEE([]byte(session + "/" + node))
	out := make([]string, 0, count)
	for r := 0; r < count; r++ {
		out = append(out, fmt.Sprintf("02:%02x:%02x:%02x:%02x:%02x",
			(base>>24)&0xFF, (base>>16)&0xFF, (base>>8)&0xFF, base&0xFF, r&0xFF))
	}
	return out
}

// hwsimSignalOffset returns the byte offset of HWSIM_ATTR_SIGNAL (int32 LE dBm) inside a netlink hwsim message.
func hwsimSignalOffset(msg []byte) (int, bool) {
	if len(msg) < hwsimHdrLen || len(msg) > hwsimMsgMax {
		return 0, false
	}
	end := int(binary.LittleEndian.Uint32(msg[0:4]))
	if end > len(msg) || end < hwsimHdrLen {
		return 0, false
	}
	pos := hwsimHdrLen
	found := -1
	for i := 0; i < hwsimAttrsMax && pos+4 <= end; i++ {
		size := int(binary.LittleEndian.Uint16(msg[pos : pos+2]))
		kind := binary.LittleEndian.Uint16(msg[pos+2 : pos+4])
		if size < 4 || pos+size > end {
			return 0, false
		}
		if kind&nlaTypeMask == hwsimAttrSignal {
			if found >= 0 || size != 8 {
				return 0, false
			}
			found = pos + 4
		}
		pos += (size + 3) &^ 3
	}
	if pos+4 <= end || found < 0 {
		return 0, false
	}
	return found, true
}

func hwsimFrameBytes(msg []byte) []byte {
	if len(msg) < hwsimHdrLen || len(msg) > hwsimMsgMax {
		return nil
	}
	end := int(binary.LittleEndian.Uint32(msg[0:4]))
	if end > len(msg) {
		return nil
	}
	pos := hwsimHdrLen
	for pos+4 <= end {
		size := int(binary.LittleEndian.Uint16(msg[pos : pos+2]))
		kind := binary.LittleEndian.Uint16(msg[pos+2 : pos+4])
		if size < 4 || pos+size > end {
			return nil
		}
		if kind&nlaTypeMask == hwsimAttrFrame {
			return msg[pos+4 : pos+size]
		}
		pos += (size + 3) &^ 3
	}
	return nil
}

func patchHWSIMSignal(b64 string, sigOffset int, rawMsg []byte, rssi float64) string {
	clamped := int32(math.Round(math.Max(-95.0, math.Min(-20.0, rssi))))
	cp := make([]byte, len(rawMsg))
	copy(cp, rawMsg)
	binary.LittleEndian.PutUint32(cp[sigOffset:sigOffset+4], uint32(clamped))
	return base64.StdEncoding.EncodeToString(cp)
}

func deliverProb(rssi, sens float64) float64 {
	hi := sens + 5.0
	lo := sens - 5.0
	if rssi >= hi {
		return 1.0
	}
	if rssi <= lo {
		return 0.0
	}
	return (rssi - lo) / (hi - lo)
}

type posCacheEntry struct {
	checked time.Time
	pos     map[string]wirelessctl.Pos
}

type arbiterPosStore struct {
	mu    sync.Mutex
	dir   string
	cache map[string]posCacheEntry
}

func newArbiterPosStore(dir string) *arbiterPosStore {
	return &arbiterPosStore{dir: dir, cache: make(map[string]posCacheEntry)}
}

func (ps *arbiterPosStore) get(session string) map[string]wirelessctl.Pos {
	ps.mu.Lock()
	if e, ok := ps.cache[session]; ok && time.Since(e.checked) < arbiterScanInterval {
		ps.mu.Unlock()
		return e.pos
	}
	ps.mu.Unlock()

	pos := readSessionPositions(filepath.Join(ps.dir, session))
	ps.mu.Lock()
	ps.cache[session] = posCacheEntry{checked: time.Now(), pos: pos}
	ps.mu.Unlock()
	return pos
}

func readSessionPositions(sessDir string) map[string]wirelessctl.Pos {
	markerInfo, err := os.Lstat(filepath.Join(sessDir, "airduct-rf"))
	if err != nil || !markerInfo.Mode().IsRegular() {
		return nil
	}
	pf := filepath.Join(sessDir, "airduct-pos.json")
	info, err := os.Lstat(pf)
	if err != nil || !info.Mode().IsRegular() || info.Size() > arbiterPosMaxBytes {
		return nil
	}
	if time.Since(info.ModTime()) > arbiterPosStale || time.Since(info.ModTime()) < -arbiterPosStale {
		return nil
	}
	b, err := os.ReadFile(pf)
	if err != nil {
		return nil
	}
	var raw map[string][]float64
	if err := json.Unmarshal(b, &raw); err != nil {
		return nil
	}
	out := make(map[string]wirelessctl.Pos, len(raw))
	for k, v := range raw {
		if len(v) >= 2 && !math.IsNaN(v[0]) && !math.IsNaN(v[1]) && math.Abs(v[0]) <= 1e6 && math.Abs(v[1]) <= 1e6 {
			out[k] = wirelessctl.Pos{X: v[0], Y: v[1]}
		}
	}
	return out
}

type capFile struct {
	f    *os.File
	size int64
}

type rangeDeauthState struct {
	mu       sync.Mutex
	bssidAP  map[string]map[string]string    // session -> bssidHex -> apNode
	lastSent map[string]map[string]time.Time // session -> staNode:bssidHex -> ts
}

func newRangeDeauthState() *rangeDeauthState {
	return &rangeDeauthState{
		bssidAP:  make(map[string]map[string]string),
		lastSent: make(map[string]map[string]time.Time),
	}
}

func buildDeauthFrame(dstMAC, srcMAC, bssid []byte) []byte {
	f := make([]byte, 26)
	f[0] = 0xc0 // Mgmt Deauthentication
	f[1] = 0x00
	copy(f[4:10], dstMAC)
	copy(f[10:16], srcMAC)
	copy(f[16:22], bssid)
	binary.LittleEndian.PutUint16(f[24:26], 7) // Reason 7: Class 3 frame from nonassociated STA
	return f
}

func hwsimWithFrame(msg, frame []byte) ([]byte, bool) {
	if len(msg) < hwsimHdrLen || len(msg) > hwsimMsgMax {
		return nil, false
	}
	end := int(binary.LittleEndian.Uint32(msg[0:4]))
	if end > len(msg) {
		return nil, false
	}
	pos := hwsimHdrLen
	for pos+4 <= end {
		size := int(binary.LittleEndian.Uint16(msg[pos : pos+2]))
		kind := binary.LittleEndian.Uint16(msg[pos+2 : pos+4])
		if size < 4 || pos+size > end {
			return nil, false
		}
		if kind&nlaTypeMask == hwsimAttrFrame {
			padLen := (-len(frame)) & 3
			next := pos + ((size + 3) &^ 3)
			out := make([]byte, 0, len(msg)+len(frame))
			out = append(out, msg[:pos]...)
			var ah [4]byte
			binary.LittleEndian.PutUint16(ah[0:2], uint16(4+len(frame)))
			copy(ah[2:4], msg[pos+2:pos+4])
			out = append(out, ah[:]...)
			out = append(out, frame...)
			out = append(out, make([]byte, padLen)...)
			if next < end {
				out = append(out, msg[next:end]...)
			}
			binary.LittleEndian.PutUint32(out[0:4], uint32(len(out)))
			return out, true
		}
		pos += (size + 3) &^ 3
	}
	return nil, false
}

func (rd *rangeDeauthState) pruneSessions(active map[string]bool) {
	rd.mu.Lock()
	defer rd.mu.Unlock()
	for sid := range rd.bssidAP {
		if !active[sid] {
			delete(rd.bssidAP, sid)
		}
	}
	for sid := range rd.lastSent {
		if !active[sid] {
			delete(rd.lastSent, sid)
		}
	}
}

func (rd *rangeDeauthState) observeAndCheck(session, srcNode string, rawMsg, frame []byte, rssiByAP func(apNode string) (float64, bool), sens float64) (string, []byte, bool) {
	if len(frame) < 24 {
		return "", nil, false
	}
	fc := frame[0]
	dsFlags := frame[1] & 0x03
	ftype := (fc >> 2) & 0x03
	subtype := (fc >> 4) & 0x0f
	addr1 := frame[4:10]
	addr2 := frame[10:16]
	addr3 := frame[16:22]

	rd.mu.Lock()
	defer rd.mu.Unlock()
	if rd.bssidAP[session] == nil {
		rd.bssidAP[session] = make(map[string]string)
		rd.lastSent[session] = make(map[string]time.Time)
	}
	// Beacon (8), ProbeResp (5), AssocResp (1), ReassocResp (3) advertise AP ownership of BSSID (addr3).
	if ftype == 0 && (subtype == 8 || subtype == 5 || subtype == 1 || subtype == 3) {
		bssidKey := fmt.Sprintf("%x", addr3)
		rd.bssidAP[session][bssidKey] = srcNode
		return "", nil, false
	}
	// Resolve BSSID and STA MAC properly per IEEE 802.11 frame direction:
	// - Mgmt AssocReq/ReassocReq (type=0, subtype=0|2): BSSID=addr3, STA=addr2
	// - Data ToDS=1, FromDS=0 (type=2, dsFlags=1, STA->AP): BSSID=addr1, STA=addr2
	// Ignore FromDS=1 (AP->STA), WDS (dsFlags=3), and IBSS (dsFlags=0) data frames.
	var bssid, staMAC []byte
	if ftype == 2 {
		if dsFlags != 0x01 {
			return "", nil, false
		}
		bssid, staMAC = addr1, addr2
	} else if ftype == 0 && (subtype == 0 || subtype == 2) {
		bssid, staMAC = addr3, addr2
	} else {
		return "", nil, false
	}

	bssidKey := fmt.Sprintf("%x", bssid)
	apNode, known := rd.bssidAP[session][bssidKey]
	if !known || apNode == srcNode {
		return "", nil, false
	}
	rssi, ok := rssiByAP(apNode)
	if !ok || deliverProb(rssi, sens) > 0 {
		return "", nil, false
	}
	rk := srcNode + ":" + bssidKey
	if last := rd.lastSent[session][rk]; time.Since(last) < time.Second {
		return "", nil, false
	}
	rd.lastSent[session][rk] = time.Now()
	deauth := buildDeauthFrame(staMAC, bssid, bssid)
	forged, ok := hwsimWithFrame(rawMsg, deauth)
	if !ok {
		return "", nil, false
	}
	return base64.StdEncoding.EncodeToString(forged), deauth, true
}

type arbiter struct {
	cfg      arbiterConfig
	wstore   *wirelessctl.Store
	posStore *arbiterPosStore
	relay    *meshRelay
	deauth   *rangeDeauthState
	rng      *rand.Rand
	rngMu    sync.Mutex

	mu    sync.RWMutex
	peers map[string]map[string]*arbiterLink // session -> node -> link
	caps  map[string]*capFile
}

func newArbiter(cfg arbiterConfig, wstore *wirelessctl.Store, relay *meshRelay) *arbiter {
	return &arbiter{
		cfg:      cfg,
		wstore:   wstore,
		posStore: newArbiterPosStore(cfg.PosDir),
		relay:    relay,
		deauth:   newRangeDeauthState(),
		rng:      rand.New(rand.NewSource(time.Now().UnixNano())),
		peers:    make(map[string]map[string]*arbiterLink),
		caps:     make(map[string]*capFile),
	}
}

func (a *arbiter) injectRemote(session, srcNode, b64 string) {
	a.mu.RLock()
	m := a.peers[session]
	targets := make([]*arbiterLink, 0, len(m))
	for nid, p := range m {
		if nid != srcNode {
			targets = append(targets, p)
		}
	}
	a.mu.RUnlock()
	for _, p := range targets {
		p.enqueueFrame(b64)
	}
}

func (a *arbiter) join(l *arbiterLink) {
	a.mu.Lock()
	if a.peers[l.session] == nil {
		a.peers[l.session] = make(map[string]*arbiterLink)
	}
	a.peers[l.session][l.node] = l
	a.mu.Unlock()
}

func (a *arbiter) leave(l *arbiterLink) {
	a.mu.Lock()
	if m := a.peers[l.session]; m != nil && m[l.node] == l {
		delete(m, l.node)
		if len(m) == 0 {
			delete(a.peers, l.session)
		}
	}
	a.mu.Unlock()
}

func (a *arbiter) sessionPeers(self *arbiterLink) []*arbiterLink {
	a.mu.RLock()
	defer a.mu.RUnlock()
	m := a.peers[self.session]
	out := make([]*arbiterLink, 0, len(m))
	for _, p := range m {
		if p != self {
			out = append(out, p)
		}
	}
	return out
}

func (a *arbiter) captureFrame(session string, frame []byte) {
	if len(frame) == 0 {
		return
	}
	marker := filepath.Join(a.cfg.PosDir, session, "wifi-capture")
	if _, err := os.Stat(marker); err != nil {
		a.mu.Lock()
		if cf := a.caps[session]; cf != nil {
			_ = cf.f.Close()
			delete(a.caps, session)
		}
		a.mu.Unlock()
		return
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	cf := a.caps[session]
	if cf == nil {
		p := filepath.Join(a.cfg.PosDir, session, "wifi-capture.pcap")
		f, err := os.OpenFile(p, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
		if err != nil {
			return
		}
		var gh [24]byte
		binary.LittleEndian.PutUint32(gh[0:4], pcapMagic)
		binary.LittleEndian.PutUint16(gh[4:6], 2)
		binary.LittleEndian.PutUint16(gh[6:8], 4)
		binary.LittleEndian.PutUint32(gh[16:20], 65535)
		binary.LittleEndian.PutUint32(gh[20:24], dltIEEE80211)
		if _, err := f.Write(gh[:]); err != nil {
			_ = f.Close()
			return
		}
		cf = &capFile{f: f, size: 24}
		a.caps[session] = cf
	}
	if cf.size+int64(16+len(frame)) > a.cfg.CaptureMax {
		_ = cf.f.Close()
		delete(a.caps, session)
		_ = os.Rename(marker, marker+".limit")
		return
	}
	now := time.Now()
	var rh [16]byte
	binary.LittleEndian.PutUint32(rh[0:4], uint32(now.Unix()))
	binary.LittleEndian.PutUint32(rh[4:8], uint32(now.Nanosecond()/1000))
	binary.LittleEndian.PutUint32(rh[8:12], uint32(len(frame)))
	binary.LittleEndian.PutUint32(rh[12:16], uint32(len(frame)))
	_, _ = cf.f.Write(rh[:])
	_, _ = cf.f.Write(frame)
	cf.size += int64(16 + len(frame))
}

func (a *arbiter) flood(src *arbiterLink, b64 string) {
	a.join(src) // Join medium only after the guest actively speaks on this port.
	var frame []byte
	raw, decErr := base64.StdEncoding.DecodeString(b64)
	if decErr == nil {
		if frame = hwsimFrameBytes(raw); len(frame) > 0 {
			a.captureFrame(src.session, frame)
		}
	}
	// Relay frame cross-host over HMAC-authenticated :9055 link (no loop-back).
	if a.relay != nil {
		a.relay.broadcast(src.session, src.node, b64)
	}
	peers := a.sessionPeers(src)
	if len(peers) == 0 {
		return
	}
	pos := map[string]wirelessctl.Pos(nil)
	if a.cfg.RFTier > 0 {
		pos = a.posStore.get(src.session)
	}
	if len(pos) == 0 {
		for _, p := range peers {
			p.enqueueFrame(b64)
		}
		return
	}
	sigOff, hasSig := -1, false
	if decErr == nil {
		sigOff, hasSig = hwsimSignalOffset(raw)
	}
	m := a.wstore.GetModel(src.session)
	srcPos, srcOK := pos[src.node]
	for _, p := range peers {
		dstPos, dstOK := pos[p.node]
		if !srcOK || !dstOK {
			p.enqueueFrame(b64) // fail open when either endpoint lacks coordinates
			continue
		}
		rssi, _, _ := wirelessctl.ComputeRSSI(m, src.node, srcPos, dstPos, true)
		prob := deliverProb(rssi, m.RxSensitivityDBM)
		a.rngMu.Lock()
		drop := a.rng.Float64() >= prob
		a.rngMu.Unlock()
		if drop {
			continue
		}
		if hasSig {
			p.enqueueFrame(patchHWSIMSignal(b64, sigOff, raw, rssi))
		} else {
			p.enqueueFrame(b64)
		}
	}
	// RangeDeauth: if STA transmits to an AP that is completely out of range, inject and capture forged deauth.
	if decErr == nil && len(frame) >= 24 && srcOK {
		if forgedB64, deauthFrame, sendDeauth := a.deauth.observeAndCheck(src.session, src.node, raw, frame, func(apNode string) (float64, bool) {
			apPos, ok := pos[apNode]
			if !ok {
				return 0, false
			}
			rssi, _, _ := wirelessctl.ComputeRSSI(m, apNode, apPos, srcPos, true)
			return rssi, true
		}, m.RxSensitivityDBM); sendDeauth {
			a.captureFrame(src.session, deauthFrame)
			src.enqueueFrame(forgedB64)
		}
	}
}

type outItem struct {
	data    []byte
	isFrame bool
}

type arbiterLink struct {
	arb       *arbiter
	path      string
	session   string
	node      string
	kind      string
	conn      net.Conn
	mu        sync.Mutex
	out       []outItem
	frameUsed int
	closed    bool
	cond      *sync.Cond
}

func newArbiterLink(arb *arbiter, path, session, node, kind string, conn net.Conn) *arbiterLink {
	l := &arbiterLink{
		arb:     arb,
		path:    path,
		session: session,
		node:    node,
		kind:    kind,
		conn:    conn,
	}
	l.cond = sync.NewCond(&l.mu)
	return l
}

func encodeUvarintJSON(obj any) ([]byte, error) {
	payload, err := json.Marshal(obj)
	if err != nil {
		return nil, err
	}
	var hdr [10]byte
	n := binary.PutUvarint(hdr[:], uint64(len(payload)))
	out := make([]byte, n+len(payload))
	copy(out[:n], hdr[:n])
	copy(out[n:], payload)
	return out, nil
}

func (l *arbiterLink) enqueue(obj any, isFrame bool) {
	b, err := encodeUvarintJSON(obj)
	if err != nil {
		return
	}
	l.mu.Lock()
	if l.closed {
		l.mu.Unlock()
		return
	}
	if isFrame && l.frameUsed+len(b) > arbiterSendQueueMax {
		l.mu.Unlock()
		return
	}
	if isFrame {
		l.frameUsed += len(b)
	}
	l.out = append(l.out, outItem{data: b, isFrame: isFrame})
	l.cond.Signal()
	l.mu.Unlock()
}

func (l *arbiterLink) enqueueFrame(b64 string) {
	l.enqueue(map[string]any{
		"jsonrpc": "2.0",
		"method":  "injectFrame",
		"params":  b64,
	}, true)
}

func (l *arbiterLink) close() {
	l.mu.Lock()
	if l.closed {
		l.mu.Unlock()
		return
	}
	l.closed = true
	l.cond.Broadcast()
	l.mu.Unlock()
	_ = l.conn.Close()
}

func (l *arbiterLink) writeLoop() {
	for {
		l.mu.Lock()
		for !l.closed && len(l.out) == 0 {
			l.cond.Wait()
		}
		if l.closed {
			l.mu.Unlock()
			return
		}
		batch := l.out
		l.out = nil
		l.frameUsed = 0
		l.mu.Unlock()
		for _, it := range batch {
			_ = l.conn.SetWriteDeadline(time.Now().Add(5 * time.Second))
			if _, err := l.conn.Write(it.data); err != nil {
				l.close()
				return
			}
		}
	}
}

func (l *arbiterLink) run() {
	defer func() {
		l.arb.leave(l)
		l.close()
	}()
	if l.kind == "data" {
		// Split-port guests leave airduct.data idle; drain & discard cleanly.
		_, _ = io.Copy(io.Discard, l.conn)
		return
	}
	go l.writeLoop()
	for {
		frame, err := ReadUvarintFrame(l.conn)
		if err != nil {
			return
		}
		var msg RPCMessage
		if err := json.Unmarshal(frame, &msg); err != nil {
			continue
		}
		if msg.Method == "" {
			continue // reply to injectFrame -> ignore
		}
		l.arb.join(l)
		l.handleRequest(msg)
	}
}

func (l *arbiterLink) handleRequest(msg RPCMessage) {
	reply := func(res any) {
		if len(msg.ID) == 0 || string(msg.ID) == "null" {
			return
		}
		l.enqueue(RPCMessage{JSONRPC: "2.0", ID: msg.ID, Result: res}, false)
	}
	switch msg.Method {
	case "macRequest":
		var p struct {
			Count int `json:"count"`
		}
		_ = json.Unmarshal(msg.Params, &p)
		reply(map[string]any{
			"status": "success",
			"macs":   allocParityMACs(l.arb.cfg.HostID, l.session, l.node, p.Count),
		})
	case "hostnameRequest":
		reply(map[string]any{
			"status":   "success",
			"hostname": fmt.Sprintf("pnet-%s-%s", l.session, l.node),
		})
	case "sendFrame":
		reply(map[string]any{"status": "success"})
		var b64 string
		if json.Unmarshal(msg.Params, &b64) == nil && b64 != "" {
			l.arb.flood(l, b64)
		}
	case "injectFrame":
		reply(map[string]any{"status": "success"})
	case "getWirelessInfo":
		reply(map[string]any{"status": "success", "interfaces": []any{}})
	case "ping":
		if l.kind == "single" && l.arb.cfg.PingMode == "object" {
			reply(map[string]any{"status": "success"})
		} else {
			reply("success")
		}
	case "wirelessEventMonitorReady", "wirelessInterfaceUp", "wirelessStationConnected", "wirelessStationDisconnected":
		reply(map[string]any{"status": "success"})
	default:
		if len(msg.ID) > 0 && string(msg.ID) != "null" {
			l.enqueue(RPCMessage{JSONRPC: "2.0", ID: msg.ID, Error: map[string]any{"code": -32601, "message": "unknown method: " + msg.Method}}, false)
		}
	}
}

func runArbiter(ctx context.Context, cfg arbiterConfig, wstore *wirelessctl.Store) error {
	// Single-instance abstract unix socket guard on Linux (matches airhandler.py).
	if runtime.GOOS == "linux" && cfg.GuardName != "" {
		ln, err := net.Listen("unix", "@"+cfg.GuardName)
		if err != nil {
			log.Printf("pnet-airmesh arbiter: another instance (%s) already running; exiting", cfg.GuardName)
			return nil
		}
		defer ln.Close()
	}

	loadRelayEnvFile("/etc/eve-pnet/airmesh-relay.env")
	var relay *meshRelay
	relayKey := loadRelayKey()
	relayListen := strings.TrimSpace(os.Getenv("AIRMESH_RELAY_LISTEN"))
	relayPeers := strings.Split(strings.TrimSpace(os.Getenv("AIRMESH_RELAY_PEERS")), ",")
	arb := newArbiter(cfg, wstore, nil)
	if len(relayKey) > 0 && (relayListen != "" || len(relayPeers) > 0) {
		relay = newMeshRelay(relayListen, relayPeers, relayKey, arb.injectRemote)
		arb.relay = relay
		if os.Getenv("AIRMESH_ARBITER_OWN_RELAY") == "1" {
			relay.start(ctx)
		}
	}
	rxSock := strings.TrimSpace(os.Getenv("AIRMESH_RX_SOCK"))
	if rxSock == "" {
		rxSock = airmeshRXSockDef
	}
	serveArbiterRXBridge(ctx, rxSock, arb.injectRemote)
	globs := arbiterGlobs(cfg.RunGlob)
	log.Printf("pnet-airmesh arbiter started; scanning %v (rf_tier=%d pos_dir=%s ping=%s)", globs, cfg.RFTier, cfg.PosDir, cfg.PingMode)

	var activeMu sync.Mutex
	active := make(map[string]*arbiterLink)
	defer func() {
		activeMu.Lock()
		for _, l := range active {
			l.close()
		}
		activeMu.Unlock()
	}()

	scanOnce := func() {
		present := make(map[string]bool)
		for _, g := range globs {
			matches, _ := filepath.Glob(g)
			for _, m := range matches {
				present[m] = true
			}
		}
		activeMu.Lock()
		for p, l := range active {
			if !present[p] {
				l.close()
				delete(active, p)
			}
		}
		for p := range present {
			if _, ok := active[p]; ok {
				continue
			}
			sess, node, kind, ok := parseRunPath(p)
			if !ok {
				continue
			}
			conn, err := net.DialTimeout("unix", p, 2*time.Second)
			if err != nil {
				continue
			}
			l := newArbiterLink(arb, p, sess, node, kind, conn)
			active[p] = l
			go func(path string, link *arbiterLink) {
				link.run()
				activeMu.Lock()
				if active[path] == link {
					delete(active, path)
				}
				activeMu.Unlock()
			}(p, l)
		}
		activeSessions := make(map[string]bool)
		for _, l := range active {
			activeSessions[l.session] = true
		}
		activeMu.Unlock()
		arb.deauth.pruneSessions(activeSessions)
	}

	scanOnce()
	t := time.NewTicker(arbiterScanInterval)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return nil
		case <-t.C:
			scanOnce()
		}
	}
}
