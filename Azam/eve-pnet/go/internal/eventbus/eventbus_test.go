package eventbus

import (
	"io"
	"net/http"
	"net/http/httptest"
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
