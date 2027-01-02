package consolelog

import (
	"bytes"
	"compress/gzip"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

const (
	MaxNodeLogBytes      = 10 << 20 // 10 MiB uncompressed ring cap per node
	DefaultMaxTotalBytes = 12 << 20 // 12 MiB global in-memory ceiling across all rings
)

// Entry stores one timestamped console chunk.
type Entry struct {
	Ts   int64  `json:"ts"`
	Text string `json:"text"`
}

type nodeRing struct {
	bytes      int
	entries    []Entry
	lastUsed   int64
	flushedIdx int
}

// Recorder captures persistent boot-to-now console output per (session, node) with gzip archival.
type Recorder struct {
	mu            sync.RWMutex
	dir           string
	maxSize       int
	maxTotalBytes int
	totalBytes    int
	seq           int64
	rings         map[string]*nodeRing
	nowFn         func() time.Time
}

// NewRecorder creates a persistent console history recorder rooted at dir.
func NewRecorder(dir string) *Recorder {
	return NewRecorderWithCap(dir, MaxNodeLogBytes, DefaultMaxTotalBytes)
}

// NewRecorderWithCap creates a Recorder with explicit per-node and global in-memory caps.
func NewRecorderWithCap(dir string, maxNodeBytes, maxTotalBytes int) *Recorder {
	if dir == "" {
		dir = filepath.Join(common.DataRoot, "console-logs")
	}
	if maxNodeBytes <= 0 {
		maxNodeBytes = MaxNodeLogBytes
	}
	if maxTotalBytes < 0 {
		maxTotalBytes = 0
	}
	_ = os.MkdirAll(dir, 0o750)
	return &Recorder{
		dir:           dir,
		maxSize:       maxNodeBytes,
		maxTotalBytes: maxTotalBytes,
		rings:         make(map[string]*nodeRing),
		nowFn:         time.Now,
	}
}

func keyOf(sid, nid string) string {
	return sid + ":" + nid
}

// InMemoryBytes returns the total uncompressed log bytes currently retained in RAM.
func (r *Recorder) InMemoryBytes() int {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return r.totalBytes
}

// Append records one output chunk into the bounded ring buffer.
func (r *Recorder) Append(sid, nid string, chunk []byte) {
	if len(chunk) == 0 || !common.ValidNodeID(sid) || !common.ValidNodeID(nid) {
		return
	}
	capBytes := r.maxSize
	if r.maxTotalBytes > 0 && r.maxTotalBytes < capBytes {
		capBytes = r.maxTotalBytes
	}
	if len(chunk) > capBytes {
		chunk = chunk[len(chunk)-capBytes:]
	}
	k := keyOf(sid, nid)
	txt := string(chunk)
	now := r.nowFn().Unix()
	r.mu.Lock()
	defer r.mu.Unlock()
	nr := r.rings[k]
	if nr == nil {
		nr = &nodeRing{}
		r.rings[k] = nr
	}
	r.seq++
	nr.lastUsed = r.seq
	nr.entries = append(nr.entries, Entry{Ts: now, Text: txt})
	nr.bytes += len(txt)
	r.totalBytes += len(txt)
	for nr.bytes > capBytes && len(nr.entries) > 1 {
		d := len(nr.entries[0].Text)
		nr.bytes -= d
		r.totalBytes -= d
		nr.entries = nr.entries[1:]
		if nr.flushedIdx > 0 {
			nr.flushedIdx--
		}
	}
	for r.maxTotalBytes > 0 && r.totalBytes > r.maxTotalBytes {
		var victimKey string
		var victim *nodeRing
		for rk, ring := range r.rings {
			if rk == k {
				continue
			}
			if victim == nil || ring.lastUsed < victim.lastUsed {
				victimKey = rk
				victim = ring
			}
		}
		if victim == nil {
			if len(nr.entries) > 1 {
				d := len(nr.entries[0].Text)
				nr.bytes -= d
				r.totalBytes -= d
				nr.entries = nr.entries[1:]
				if nr.flushedIdx > 0 {
					nr.flushedIdx--
				}
				continue
			}
			break
		}
		parts := strings.SplitN(victimKey, ":", 2)
		if len(parts) == 2 {
			_ = r.writeRingToDiskLocked(parts[0], parts[1], victim)
		}
		r.totalBytes -= victim.bytes
		delete(r.rings, victimKey)
	}
}

func (r *Recorder) writeRingToDiskLocked(sid, nid string, nr *nodeRing) error {
	dst, err := common.SafeJoin(r.dir, fmt.Sprintf("%s_%s.log.gz", sid, nid))
	if err != nil {
		return err
	}
	if nr == nil {
		if _, serr := os.Stat(dst); serr == nil {
			return nil
		}
		var gz bytes.Buffer
		zw := gzip.NewWriter(&gz)
		_ = zw.Close()
		return common.AtomicWriteFile(dst, gz.Bytes(), 0o640)
	}
	if nr.flushedIdx >= len(nr.entries) {
		if _, serr := os.Stat(dst); serr == nil {
			return nil
		}
		nr.flushedIdx = 0
	}
	var buf bytes.Buffer
	if existing := r.readDiskRaw(dst); len(existing) > 0 {
		buf.Write(existing)
	}
	for _, e := range nr.entries[nr.flushedIdx:] {
		fmt.Fprintf(&buf, "[%d] %s", e.Ts, e.Text)
	}
	raw := buf.Bytes()
	if len(raw) > r.maxSize {
		raw = raw[len(raw)-r.maxSize:]
	}
	var gz bytes.Buffer
	zw := gzip.NewWriter(&gz)
	_, _ = zw.Write(raw)
	_ = zw.Close()
	if err := common.AtomicWriteFile(dst, gz.Bytes(), 0o640); err != nil {
		return err
	}
	nr.flushedIdx = len(nr.entries)
	return nil
}

func (r *Recorder) readDiskRaw(dst string) []byte {
	f, err := os.Open(dst)
	if err != nil {
		return nil
	}
	defer f.Close()
	zr, err := gzip.NewReader(f)
	if err != nil {
		return nil
	}
	defer zr.Close()
	b, _ := io.ReadAll(io.LimitReader(zr, int64(r.maxSize)))
	return b
}

// Flush compresses a node's ring buffer atomically to <dir>/<sid>_<nid>.log.gz,
// merging with any previously archived disk log.
func (r *Recorder) Flush(sid, nid string) error {
	if !common.ValidNodeID(sid) || !common.ValidNodeID(nid) {
		return os.ErrInvalid
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.writeRingToDiskLocked(sid, nid, r.rings[keyOf(sid, nid)])
}

// FlushAndEvict flushes a node's ring buffer to disk and drops its in-memory ring.
func (r *Recorder) FlushAndEvict(sid, nid string) error {
	if !common.ValidNodeID(sid) || !common.ValidNodeID(nid) {
		return os.ErrInvalid
	}
	k := keyOf(sid, nid)
	r.mu.Lock()
	defer r.mu.Unlock()
	nr := r.rings[k]
	if nr == nil {
		return nil
	}
	if err := r.writeRingToDiskLocked(sid, nid, nr); err != nil {
		return err
	}
	r.totalBytes -= nr.bytes
	delete(r.rings, k)
	return nil
}

// Read returns tail lines and/or entries recorded at or after sinceUnix.
func (r *Recorder) Read(sid, nid string, sinceUnix int64, tailLines int) (string, []Entry) {
	k := keyOf(sid, nid)
	r.mu.RLock()
	nr := r.rings[k]
	if nr == nil {
		r.mu.RUnlock()
		return r.readFromDisk(sid, nid, tailLines), nil
	}
	var sb strings.Builder
	out := make([]Entry, 0, len(nr.entries))
	for _, e := range nr.entries {
		if sinceUnix > 0 && e.Ts < sinceUnix {
			continue
		}
		out = append(out, e)
		sb.WriteString(e.Text)
	}
	r.mu.RUnlock()
	text := sb.String()
	if tailLines > 0 {
		lines := strings.Split(text, "\n")
		if len(lines) > tailLines {
			text = strings.Join(lines[len(lines)-tailLines:], "\n")
		}
	}
	return text, out
}

func (r *Recorder) readFromDisk(sid, nid string, tailLines int) string {
	dst, err := common.SafeJoin(r.dir, fmt.Sprintf("%s_%s.log.gz", sid, nid))
	if err != nil {
		return ""
	}
	f, err := os.Open(dst)
	if err != nil {
		return ""
	}
	defer f.Close()
	zr, err := gzip.NewReader(f)
	if err != nil {
		return ""
	}
	defer zr.Close()
	b, _ := io.ReadAll(io.LimitReader(zr, MaxNodeLogBytes))
	text := string(b)
	if tailLines > 0 {
		lines := strings.Split(text, "\n")
		if len(lines) > tailLines {
			text = strings.Join(lines[len(lines)-tailLines:], "\n")
		}
	}
	return text
}

// Prune removes console logs when a node is wiped or session destroyed.
func (r *Recorder) Prune(sid, nid string) {
	k := keyOf(sid, nid)
	r.mu.Lock()
	if nr := r.rings[k]; nr != nil {
		r.totalBytes -= nr.bytes
		delete(r.rings, k)
	}
	r.mu.Unlock()
	if dst, err := common.SafeJoin(r.dir, fmt.Sprintf("%s_%s.log.gz", sid, nid)); err == nil {
		_ = os.Remove(dst)
	}
}

// PruneSession removes all in-memory rings and disk archives belonging to session sid.
func (r *Recorder) PruneSession(sid string) {
	if !common.ValidNodeID(sid) {
		return
	}
	prefix := sid + ":"
	r.mu.Lock()
	for k, nr := range r.rings {
		if strings.HasPrefix(k, prefix) {
			r.totalBytes -= nr.bytes
			delete(r.rings, k)
		}
	}
	r.mu.Unlock()
	if matches, err := filepath.Glob(filepath.Join(r.dir, sid+"_*.log.gz")); err == nil {
		for _, fp := range matches {
			_ = os.Remove(fp)
		}
	}
}
