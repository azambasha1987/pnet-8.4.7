package consolelog

import (
	"strings"
	"testing"
)

func TestRecorderFlushReadPrune(t *testing.T) {
	rec := NewRecorder(t.TempDir())
	rec.Append("1", "2", []byte("line1\nline2\n"))
	rec.Append("1", "2", []byte("line3\n"))
	if err := rec.Flush("1", "2"); err != nil {
		t.Fatalf("Flush: %v", err)
	}
	txt, entries := rec.Read("1", "2", 0, 2)
	if len(entries) != 2 || !strings.Contains(txt, "line3") {
		t.Fatalf("unexpected Read: txt=%q entries=%d", txt, len(entries))
	}
	// Reload from gzipped disk archive.
	rec2 := NewRecorder(rec.dir)
	diskTxt, _ := rec2.Read("1", "2", 0, 0)
	if !strings.Contains(diskTxt, "line1") || !strings.Contains(diskTxt, "line3") {
		t.Fatalf("disk reload missing lines: %q", diskTxt)
	}
	rec2.Prune("1", "2")
	if after, _ := rec2.Read("1", "2", 0, 0); after != "" {
		t.Fatalf("expected empty after prune, got %q", after)
	}
}
