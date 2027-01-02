package eventbus

import (
	"io"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"
)

func TestSSEAndHMACWebhook(t *testing.T) {
	gotSig := make(chan string, 1)
	gotBody := make(chan []byte, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		b, _ := io.ReadAll(r.Body)
		gotSig <- r.Header.Get("X-PNetLab-Signature-256")
		gotBody <- b
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	bus := NewBus(t.TempDir())
	if _, err := bus.AddWebhook(srv.URL, "top-secret", []string{"wireless.*"}, "admin"); err != nil {
		t.Fatalf("AddWebhook: %v", err)
	}
	_, ch, unsub := bus.Subscribe("wireless.", "7")
	defer unsub()

	bus.Publish("wireless.roam", "7", map[string]any{"sta": "3", "to_ap": "2"})

	select {
	case ev := <-ch:
		if ev.Type != "wireless.roam" || ev.SessionID != "7" {
			t.Fatalf("unexpected SSE event: %+v", ev)
		}
	case <-time.After(time.Second):
		t.Fatal("timed out waiting for SSE event")
	}

	select {
	case sig := <-gotSig:
		body := <-gotBody
		want := SignPayload("top-secret", body)
		if sig != want {
			t.Fatalf("bad webhook signature: got %q want %q", sig, want)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for webhook delivery")
	}
}

func TestConcurrentPublishAndUnsubscribeNoPanic(t *testing.T) {
	bus := NewBus(t.TempDir())
	var wg sync.WaitGroup
	stop := make(chan struct{})

	for p := 0; p < 4; p++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				select {
				case <-stop:
					return
				default:
					bus.Publish("wireless.roam", "1", map[string]any{"n": 1})
				}
			}
		}()
	}

	for s := 0; s < 4; s++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := 0; i < 100; i++ {
				_, _, unsub := bus.Subscribe("wireless.", "1")
				unsub()
				unsub() // idempotent double close check
			}
		}()
	}

	time.Sleep(50 * time.Millisecond)
	close(stop)
	wg.Wait()
}
