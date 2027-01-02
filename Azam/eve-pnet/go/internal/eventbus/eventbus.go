package eventbus

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"eve-pnet/internal/common"
)

// Event represents one real-time platform event emitted to SSE clients and webhooks.
type Event struct {
	ID        string         `json:"id"`
	Type      string         `json:"type"`
	SessionID string         `json:"session_id,omitempty"`
	Ts        int64          `json:"ts"`
	Data      map[string]any `json:"data,omitempty"`
}

// Webhook holds an outbound HMAC-SHA256 webhook subscription.
type Webhook struct {
	ID        string   `json:"id"`
	URL       string   `json:"url"`
	Secret    string   `json:"secret,omitempty"`
	Events    []string `json:"events"` // prefix match, e.g. ["lab.*", "wireless.roam"]
	Enabled   bool     `json:"enabled"`
	CreatedAt int64    `json:"created_at"`
	CreatedBy string   `json:"created_by"`
}

type sseSub struct {
	prefix    string
	sessionID string
	mu        sync.Mutex
	closed    bool
	ch        chan Event
}

func (s *sseSub) trySend(ev Event) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return
	}
	select {
	case s.ch <- ev:
	default:
	}
}

func (s *sseSub) close() {
	s.mu.Lock()
	if !s.closed {
		s.closed = true
		close(s.ch)
	}
	s.mu.Unlock()
}

// Bus manages SSE subscriptions and persistent HMAC-signed outbound webhooks.
type Bus struct {
	mu       sync.RWMutex
	subs     map[string]*sseSub
	hooks    map[string]*Webhook
	hookPath string
	client   *http.Client
	seq      int
}

// NewBus initializes the event bus with webhook persistence at hookPath.
func NewBus(dataDir string) *Bus {
	if dataDir == "" {
		dataDir = common.DataRoot
	}
	b := &Bus{
		subs:     make(map[string]*sseSub),
		hooks:    make(map[string]*Webhook),
		hookPath: filepath.Join(dataDir, "webhooks.json"),
		client:   &http.Client{Timeout: 8 * time.Second},
	}
	_ = b.loadHooks()
	return b
}

func (b *Bus) loadHooks() error {
	var list []*Webhook
	if err := common.ReadJSONFile(b.hookPath, &list); err != nil {
		return err
	}
	for _, h := range list {
		if h != nil && h.ID != "" {
			b.hooks[h.ID] = h
		}
	}
	return nil
}

func (b *Bus) saveHooksLocked() error {
	list := make([]*Webhook, 0, len(b.hooks))
	for _, h := range b.hooks {
		list = append(list, h)
	}
	return common.AtomicWriteJSON(b.hookPath, list, 0o600)
}

// SignPayload computes the sha256=<hex> HMAC signature sent in X-PNetLab-Signature-256.
func SignPayload(secret string, body []byte) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write(body)
	return "sha256=" + hex.EncodeToString(mac.Sum(nil))
}

// AddWebhook validates and persists a webhook subscription.
func (b *Bus) AddWebhook(rawURL, secret string, events []string, actor string) (Webhook, error) {
	u, err := url.Parse(strings.TrimSpace(rawURL))
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return Webhook{}, errors.New("webhook URL must be valid http(s)")
	}
	if len(events) == 0 {
		events = []string{"*"}
	}
	wh := &Webhook{
		ID:        "wh_" + common.RandomHex(6),
		URL:       u.String(),
		Secret:    secret,
		Events:    events,
		Enabled:   true,
		CreatedAt: time.Now().Unix(),
		CreatedBy: actor,
	}
	b.mu.Lock()
	b.hooks[wh.ID] = wh
	err = b.saveHooksLocked()
	b.mu.Unlock()
	if err != nil {
		return Webhook{}, err
	}
	cp := *wh
	cp.Secret = ""
	return cp, nil
}

// ListWebhooks returns redacted webhook configurations.
func (b *Bus) ListWebhooks() []Webhook {
	b.mu.RLock()
	defer b.mu.RUnlock()
	out := make([]Webhook, 0, len(b.hooks))
	for _, h := range b.hooks {
		cp := *h
		cp.Secret = ""
		out = append(out, cp)
	}
	return out
}

// DeleteWebhook removes a webhook subscription.
func (b *Bus) DeleteWebhook(id string) error {
	b.mu.Lock()
	defer b.mu.Unlock()
	if _, ok := b.hooks[strings.TrimSpace(id)]; !ok {
		return os.ErrNotExist
	}
	delete(b.hooks, strings.TrimSpace(id))
	return b.saveHooksLocked()
}

// Subscribe registers an SSE subscriber channel.
func (b *Bus) Subscribe(prefix, sessionID string) (string, chan Event, func()) {
	ch := make(chan Event, 64)
	id := "sse_" + common.RandomHex(6)
	b.mu.Lock()
	b.subs[id] = &sseSub{prefix: prefix, sessionID: sessionID, ch: ch}
	b.mu.Unlock()
	return id, ch, func() {
		b.mu.Lock()
		sub, ok := b.subs[id]
		if ok {
			delete(b.subs, id)
		}
		b.mu.Unlock()
		if ok {
			sub.close()
		}
	}
}

func eventMatches(patterns []string, evType string) bool {
	if len(patterns) == 0 {
		return true
	}
	for _, p := range patterns {
		if p == "*" || p == "" || p == evType {
			return true
		}
		if strings.HasSuffix(p, "*") && strings.HasPrefix(evType, strings.TrimSuffix(p, "*")) {
			return true
		}
	}
	return false
}

// Publish emits ev to all matching SSE listeners and dispatches webhooks asynchronously.
func (b *Bus) Publish(evType, sessionID string, data map[string]any) Event {
	b.mu.Lock()
	b.seq++
	ev := Event{
		ID:        "ev_" + common.RandomHex(6),
		Type:      evType,
		SessionID: sessionID,
		Ts:        time.Now().Unix(),
		Data:      data,
	}
	subs := make([]*sseSub, 0, len(b.subs))
	for _, s := range b.subs {
		subs = append(subs, s)
	}
	hooks := make([]Webhook, 0, len(b.hooks))
	for _, h := range b.hooks {
		if h.Enabled && eventMatches(h.Events, evType) {
			hooks = append(hooks, *h)
		}
	}
	b.mu.Unlock()

	for _, s := range subs {
		if s.sessionID != "" && s.sessionID != sessionID {
			continue
		}
		if s.prefix != "" && !strings.HasPrefix(evType, s.prefix) {
			continue
		}
		s.trySend(ev)
	}
	if len(hooks) > 0 {
		body, _ := json.Marshal(ev)
		for _, wh := range hooks {
			go b.deliverWebhook(wh, ev.Type, body)
		}
	}
	return ev
}

func (b *Bus) deliverWebhook(wh Webhook, evType string, body []byte) {
	backoffs := []time.Duration{0, 500 * time.Millisecond, 2 * time.Second}
	for _, wait := range backoffs {
		if wait > 0 {
			time.Sleep(wait)
		}
		req, err := http.NewRequest(http.MethodPost, wh.URL, bytes.NewReader(body))
		if err != nil {
			return
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-PNetLab-Event", evType)
		if wh.Secret != "" {
			req.Header.Set("X-PNetLab-Signature-256", SignPayload(wh.Secret, body))
		}
		resp, err := b.client.Do(req)
		if err == nil {
			_ = resp.Body.Close()
			if resp.StatusCode >= 200 && resp.StatusCode < 300 {
				return
			}
		}
	}
}
