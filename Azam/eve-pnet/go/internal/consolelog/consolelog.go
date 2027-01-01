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

const MaxNodeLogBytes = 10 << 20 // 10 MiB uncompressed ring cap per node

// Entry stores one timestamped console chunk.
type Entry struct {
	Ts   int64  `json:"ts"`
	Text string `json:"text"`
}

type nodeRing struct {
	bytes   int
	entries []Entry
}

// Recorder captures persistent boot-to-now console output per (session, node) with gzip archival.
type Recorder struct {
	mu      sync.RWMutex
	dir     string
	maxSize int
	rings   map[string]*nodeRing
	nowFn   func() time.Time
}

// NewRecorder creates a persistent console history recorder rooted at dir.
func NewRecorder(dir string) *Recorder {
	if dir == "" {
		dir = filepath.Join(common.DataRoot, "console-logs")
	}
	_ = os.MkdirAll(dir, 0o750)
	return &Recorder{
		dir:     dir,
		maxSize: MaxNodeLogBytes,
		rings:   make(map[string]*nodeRing),
		nowFn:   time.Now,
	}
}

func keyOf(sid, nid string) string {
	return sid + ":" + nid
}

// Append records one output chunk into the bounded ring buffer.
func (r *Recorder) Append(sid, nid string, chunk []byte) {
	if len(chunk) == 0 || !common.ValidNodeID(sid) || !common.ValidNodeID(nid) {
		return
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
	nr.entries = append(nr.entries, Entry{Ts: now, Text: txt})
	nr.bytes += len(txt)
	for nr.bytes > r.maxSize && len(nr.entries) > 1 {
		nr.bytes -= len(nr.entries[0].Text)
		nr.entries = nr.entries[1:]
	}
}

// Flush compresses a node's ring buffer atomically to <dir>/<sid>_<nid>.log.gz.
func (r *Recorder) Flush(sid, nid string) error {
	if !common.ValidNodeID(sid) || !common.ValidNodeID(nid) {
		return os.ErrInvalid
	}
	r.mu.RLock()
	nr := r.rings[keyOf(sid, nid)]
	var buf bytes.Buffer
	if nr != nil {
		for _, e := range nr.entries {
			fmt.Fprintf(&buf, "[%d] %s", e.Ts, e.Text)
		}
	}
	r.mu.RUnlock()

	var gz bytes.Buffer
	zw := gzip.NewWriter(&gz)
	_, _ = zw.Write(buf.Bytes())
	_ = zw.Close()

	dst, err := common.SafeJoin(r.dir, fmt.Sprintf("%s_%s.log.gz", sid, nid))
	if err != nil {
		return err
	}
	return common.AtomicWriteFile(dst, gz.Bytes(), 0o640)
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
	r.mu.Lock()
	delete(r.rings, keyOf(sid, nid))
	r.mu.Unlock()
	if dst, err := common.SafeJoin(r.dir, fmt.Sprintf("%s_%s.log.gz", sid, nid)); err == nil {
		_ = os.Remove(dst)
	}
}
