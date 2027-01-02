package consolemux

import (
	"context"
	"io"
	"net"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestConcurrentFanOutAndObserverBlock(t *testing.T) {
	dialCount := 0
	serverRead := make(chan string, 8)
	var peerSrv net.Conn

	mgr := NewManager(func(ctx context.Context, key string) (io.ReadWriteCloser, error) {
		dialCount++
		c1, c2 := net.Pipe()
		peerSrv = c2
		go func() {
			buf := make([]byte, 256)
			for {
				n, err := c2.Read(buf)
				if n > 0 {
					serverRead <- string(buf[:n])
				}
				if err != nil {
					return
				}
			}
		}()
		return c1, nil
	}, nil)
	defer mgr.CloseAll()

	ctx := context.Background()
	ui, err := mgr.Subscribe(ctx, "node:1", "ui", false)
	if err != nil {
		t.Fatalf("ui sub: %v", err)
	}
	cli, err := mgr.Subscribe(ctx, "node:1", "clirunner", false)
	if err != nil {
		t.Fatalf("cli sub: %v", err)
	}
	logSub, err := mgr.Subscribe(ctx, "node:1", "consolelog", true)
	if err != nil {
		t.Fatalf("log sub: %v", err)
	}
	truth, err := mgr.Subscribe(ctx, "node:1", "wifi-truth", false)
	if err != nil {
		t.Fatalf("truth sub: %v", err)
	}
	if dialCount != 1 {
		t.Fatalf("expected exactly 1 upstream connection, got %d", dialCount)
	}

	// Read-only observer strictly blocked from injecting keystrokes.
	if _, err := logSub.Write([]byte("reload\r")); err == nil {
		t.Fatal("observer write must be blocked")
	}

	// Exclusive write lock prevents peer collision.
	unlock, err := cli.AcquireWrite(ctx)
	if err != nil {
		t.Fatalf("AcquireWrite: %v", err)
	}
	if _, err := ui.Write([]byte("x")); err == nil {
		t.Fatal("ui write should be denied while clirunner holds write lock")
	}
	if _, err := cli.Write([]byte("show version\r")); err != nil {
		t.Fatalf("cli write failed: %v", err)
	}
	unlock()

	select {
	case got := <-serverRead:
		if got != "show version\r" {
			t.Fatalf("unexpected upstream write: %q", got)
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for upstream write")
	}

	// Broadcast reaches all 4 subscribers simultaneously.
	_, _ = peerSrv.Write([]byte("IOS-XE 17.18.02\r\n"))
	for name, ch := range map[string]chan []byte{"ui": ui.Ch, "cli": cli.Ch, "log": logSub.Ch, "truth": truth.Ch} {
		select {
		case got := <-ch:
			if !strings.Contains(string(got), "IOS-XE") {
				t.Fatalf("%s got %q", name, got)
			}
		case <-time.After(time.Second):
			t.Fatalf("%s timed out waiting for fan-out", name)
		}
	}

	ui.Close()
	cli.Close()
	logSub.Close()
	truth.Close()
	if mgr.ActiveNodes() != 0 {
		t.Fatalf("expected 0 active buses after unsubscribe, got %d", mgr.ActiveNodes())
	}
}

func TestConcurrentCloseAndCollidingSubscriberIDs(t *testing.T) {
	c1, c2 := net.Pipe()
	defer c2.Close()

	mgr := NewManager(func(ctx context.Context, key string) (io.ReadWriteCloser, error) {
		return c1, nil
	}, nil)
	defer mgr.CloseAll()

	ctx := context.Background()
	// 5 subscribers with identical clientID must all receive unique IDs (no overwrite/orphan).
	seen := map[string]bool{}
	subs := make([]*Subscriber, 0, 5)
	for i := 0; i < 5; i++ {
		s, err := mgr.Subscribe(ctx, "node:dup", "tab", false)
		if err != nil {
			t.Fatalf("sub %d: %v", i, err)
		}
		if seen[s.ID] {
			t.Fatalf("duplicate subscriber ID assigned: %q", s.ID)
		}
		seen[s.ID] = true
		subs = append(subs, s)
	}

	// Hammer readLoop with output while concurrently unsubscribing/resubscribing — zero panic expected.
	stopWrite := make(chan struct{})
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		msg := []byte("router-serial-burst-0123456789\r\n")
		for {
			select {
			case <-stopWrite:
				return
			default:
				_ = c2.SetWriteDeadline(time.Now().Add(50 * time.Millisecond))
				_, _ = c2.Write(msg)
			}
		}
	}()

	for _, s := range subs {
		s.Close()
	}
	for round := 0; round < 30; round++ {
		s, err := mgr.Subscribe(ctx, "node:dup", "tab", false)
		if err != nil {
			break
		}
		go func(sub *Subscriber) {
			time.Sleep(time.Millisecond)
			sub.Close()
		}(s)
	}
	time.Sleep(30 * time.Millisecond)
	close(stopWrite)
	wg.Wait()
}

func TestConcurrentCloseAllDuringActiveReadLoopNoPanic(t *testing.T) {
	ctx := context.Background()
	for round := 0; round < 60; round++ {
		c1, c2 := net.Pipe()
		mgr := NewManager(func(ctx context.Context, key string) (io.ReadWriteCloser, error) {
			return c1, nil
		}, nil)

		s1, err := mgr.Subscribe(ctx, "node:race", "c1", false)
		if err != nil {
			t.Fatalf("round %d sub1: %v", round, err)
		}
		s2, err := mgr.Subscribe(ctx, "node:race", "c2", false)
		if err != nil {
			t.Fatalf("round %d sub2: %v", round, err)
		}

		stopW := make(chan struct{})
		var wg sync.WaitGroup
		wg.Add(1)
		go func() {
			defer wg.Done()
			payload := []byte("serial-data-stream\r\n")
			for {
				select {
				case <-stopW:
					return
				default:
					_ = c2.SetWriteDeadline(time.Now().Add(20 * time.Millisecond))
					if _, werr := c2.Write(payload); werr != nil {
						return
					}
				}
			}
		}()

		// Concurrently close bus and individual subscribers while readLoop is delivering chunks.
		go mgr.CloseAll()
		go s1.Close()
		go s2.Close()

		time.Sleep(time.Millisecond)
		close(stopW)
		_ = c2.Close()
		wg.Wait()
		mgr.CloseAll()
	}
}
