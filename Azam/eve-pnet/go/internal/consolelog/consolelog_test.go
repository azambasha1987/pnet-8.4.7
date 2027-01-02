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

func TestRecorderGlobalMemoryCapEvictsToDisk(t *testing.T) {
	rec := NewRecorderWithCap(t.TempDir(), 1024, 1500)
	chunk1 := strings.Repeat("A", 600) + "\n"
	chunk2 := strings.Repeat("B", 600) + "\n"
	chunk3 := strings.Repeat("C", 600) + "\n"

	rec.Append("1", "1", []byte(chunk1))
	rec.Append("1", "2", []byte(chunk2))
	rec.Append("1", "3", []byte(chunk3))

	if ram := rec.InMemoryBytes(); ram > 1500 {
		t.Fatalf("expected InMemoryBytes <= 1500, got %d", ram)
	}
	// Node 1 was oldest and evicted to disk, but Read must still return its archived output.
	got1, _ := rec.Read("1", "1", 0, 0)
	if !strings.Contains(got1, strings.Repeat("A", 100)) {
		t.Fatalf("expected evicted node 1 output readable from disk, got %q", got1)
	}
	// PruneSession clears remaining rings & archives.
	rec.PruneSession("1")
	if ram := rec.InMemoryBytes(); ram != 0 {
		t.Fatalf("expected 0 RAM after PruneSession, got %d", ram)
	}
	if gotAfter, _ := rec.Read("1", "1", 0, 0); gotAfter != "" {
		t.Fatalf("expected empty after PruneSession, got %q", gotAfter)
	}
}

func TestRecorderOversizedChunkAndFlushMergesDisk(t *testing.T) {
	dir := t.TempDir()
	rec := NewRecorderWithCap(dir, 4096, 1024)

	// Single chunk larger than maxTotalBytes must be capped to <= maxTotalBytes.
	huge := strings.Repeat("X", 2000) + "\n"
	rec.Append("2", "1", []byte(huge))
	if ram := rec.InMemoryBytes(); ram > 1024 {
		t.Fatalf("expected InMemoryBytes <= 1024 on oversized chunk, got %d", ram)
	}

	// Evict node (2,1) to disk, append new data to (2,1), then Flush() — prior evicted data must remain!
	if err := rec.FlushAndEvict("2", "1"); err != nil {
		t.Fatalf("FlushAndEvict: %v", err)
	}
	rec.Append("2", "1", []byte("NEW_AFTER_EVICT\n"))
	if err := rec.Flush("2", "1"); err != nil {
		t.Fatalf("Flush after re-append: %v", err)
	}
	// Reload in a fresh Recorder (empty memory) and verify both prior evicted data and new data exist on disk.
	rec2 := NewRecorderWithCap(dir, 4096, 1024)
	diskTxt, _ := rec2.Read("2", "1", 0, 0)
	if !strings.Contains(diskTxt, strings.Repeat("X", 100)) || !strings.Contains(diskTxt, "NEW_AFTER_EVICT") {
		t.Fatalf("Flush clobbered previously evicted disk log: %q", diskTxt)
	}
}
