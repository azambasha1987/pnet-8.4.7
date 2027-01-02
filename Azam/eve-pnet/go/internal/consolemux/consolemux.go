package consolemux

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"sync"
	"time"
)

const (
	defaultRingCap = 16 * 1024
	defaultSubBuf  = 64
	defaultIdleTTL = 30 * time.Second
)

// DialFunc opens the single shared upstream console stream for a node key.
type DialFunc func(ctx context.Context, nodeKey string) (io.ReadWriteCloser, error)

// Subscriber represents one consumer attached to a node's shared console bus.
type Subscriber struct {
	ID       string
	Observer bool // read-only observer: strictly blocked from writing keystrokes
	Ch       chan []byte
	done     chan struct{}
	doneOnce sync.Once
	bus      *nodeBus
	mgr      *Manager
	key      string
	closed   bool
	chClosed bool
	mu       sync.Mutex
}

func (s *Subscriber) markDone() {
	s.doneOnce.Do(func() {
		if s.done != nil {
			close(s.done)
		}
	})
}

func (s *Subscriber) trySend(cp []byte) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.chClosed || s.closed {
		return
	}
	select {
	case <-s.done:
	case s.Ch <- cp:
	default:
		// Slow subscriber drop guard: never stall upstream serial read or peer UI tabs.
	}
}

func (s *Subscriber) closeChan() {
	s.markDone()
	s.mu.Lock()
	if !s.chClosed {
		s.chClosed = true
		close(s.Ch)
	}
	s.mu.Unlock()
}

// Write sends bytes to the upstream serial line (blocked for read-only observers).
func (s *Subscriber) Write(p []byte) (int, error) {
	if s.Observer {
		return 0, errors.New("read-only console observer cannot write")
	}
	return s.bus.write(s.ID, p)
}

// AcquireWrite grants exclusive write arbitration to this subscriber (e.g., for clirunner / wifi-truth).
func (s *Subscriber) AcquireWrite(ctx context.Context) (func(), error) {
	if s.Observer {
		return nil, errors.New("read-only console observer cannot acquire write lock")
	}
	return s.bus.acquireWrite(ctx, s.ID)
}

// Close detaches this subscriber cleanly without closing other clients' console view.
func (s *Subscriber) Close() {
	s.mu.Lock()
	if s.closed {
		s.mu.Unlock()
		return
	}
	s.closed = true
	s.mu.Unlock()
	s.mgr.unsubscribe(s.key, s.ID)
}

type nodeBus struct {
	mu       sync.Mutex
	conn     io.ReadWriteCloser
	ring     []byte
	ringCap  int
	subs     map[string]*Subscriber
	writerID string
	writeCh  chan struct{} // buffered(1) semaphore
	closed   bool
	onData   func(key string, chunk []byte)
}

func newNodeBus(conn io.ReadWriteCloser, ringCap int, onData func(string, []byte), key string) *nodeBus {
	if ringCap <= 0 {
		ringCap = defaultRingCap
	}
	b := &nodeBus{
		conn:    conn,
		ringCap: ringCap,
		subs:    make(map[string]*Subscriber),
		writeCh: make(chan struct{}, 1),
		onData:  onData,
	}
	go b.readLoop(key)
	return b
}

func (b *nodeBus) readLoop(key string) {
	buf := make([]byte, 4096)
	for {
		n, err := b.conn.Read(buf)
		if n > 0 {
			chunk := make([]byte, n)
			copy(chunk, buf[:n])
			b.mu.Lock()
			if len(chunk) >= b.ringCap {
				b.ring = append(b.ring[:0], chunk[len(chunk)-b.ringCap:]...)
			} else {
				b.ring = append(b.ring, chunk...)
				if len(b.ring) > b.ringCap {
					b.ring = append([]byte(nil), b.ring[len(b.ring)-b.ringCap:]...)
				}
			}
			subs := make([]*Subscriber, 0, len(b.subs))
			for _, sub := range b.subs {
				subs = append(subs, sub)
			}
			cb := b.onData
			b.mu.Unlock()

			if cb != nil {
				cb(key, chunk)
			}
			for _, sub := range subs {
				cp := make([]byte, len(chunk))
				copy(cp, chunk)
				sub.trySend(cp)
			}
		}
		if err != nil {
			b.closeAll()
			return
		}
	}
}

func (b *nodeBus) closeAll() {
	b.mu.Lock()
	if b.closed {
		b.mu.Unlock()
		return
	}
	b.closed = true
	conn := b.conn
	subs := make([]*Subscriber, 0, len(b.subs))
	for _, s := range b.subs {
		subs = append(subs, s)
	}
	b.subs = make(map[string]*Subscriber)
	b.mu.Unlock()
	if conn != nil {
		_ = conn.Close()
	}
	for _, s := range subs {
		s.closeChan()
	}
}

func (b *nodeBus) acquireWrite(ctx context.Context, ownerID string) (func(), error) {
	select {
	case b.writeCh <- struct{}{}:
		b.mu.Lock()
		if b.closed {
			b.mu.Unlock()
			<-b.writeCh
			return nil, errors.New("console bus closed")
		}
		b.writerID = ownerID
		b.mu.Unlock()
		var once sync.Once
		return func() {
			once.Do(func() {
				b.mu.Lock()
				if b.writerID == ownerID {
					b.writerID = ""
				}
				b.mu.Unlock()
				<-b.writeCh
			})
		}, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

func (b *nodeBus) write(ownerID string, p []byte) (int, error) {
	b.mu.Lock()
	if b.closed {
		b.mu.Unlock()
		return 0, errors.New("console bus closed")
	}
	if b.writerID != "" && b.writerID != ownerID {
		b.mu.Unlock()
		return 0, errors.New("console write lock held by " + b.writerID)
	}
	conn := b.conn
	b.mu.Unlock()
	return conn.Write(p)
}

// Manager maintains at most one upstream serial-console stream per node key and fans out
// concurrently to web UI, clirunner, consolelog, and pnet-wifi-truth with zero "console busy".
type Manager struct {
	mu      sync.Mutex
	dialFn  DialFunc
	buses   map[string]*nodeBus
	onData  func(key string, chunk []byte)
	seq     int64
	ringCap int
	idleTTL time.Duration
}

// NewManager creates a shared console multiplexer. If dialFn is nil, DefaultDial connects
// to unix://<key> or tcp://<key>.
func NewManager(dialFn DialFunc, onData func(key string, chunk []byte)) *Manager {
	if dialFn == nil {
		dialFn = DefaultDial
	}
	return &Manager{
		dialFn:  dialFn,
		buses:   make(map[string]*nodeBus),
		onData:  onData,
		ringCap: defaultRingCap,
		idleTTL: defaultIdleTTL,
	}
}

// DefaultDial opens either a UNIX socket path or TCP host:port.
func DefaultDial(ctx context.Context, addr string) (io.ReadWriteCloser, error) {
	var d net.Dialer
	network := "tcp"
	if len(addr) > 0 && (addr[0] == '/' || addr[0] == '.') {
		network = "unix"
	}
	return d.DialContext(ctx, network, addr)
}

// Subscribe attaches a new client to key, replaying up to 16 KB of recent console buffer.
func (m *Manager) Subscribe(ctx context.Context, key, clientID string, observer bool) (*Subscriber, error) {
	m.mu.Lock()
	b := m.buses[key]
	if b == nil || b.isClosed() {
		conn, err := m.dialFn(ctx, key)
		if err != nil {
			m.mu.Unlock()
			return nil, err
		}
		b = newNodeBus(conn, m.ringCap, m.onData, key)
		m.buses[key] = b
	}
	m.seq++
	id := clientID
	if id == "" {
		id = "sub"
	}
	b.mu.Lock()
	baseID := id
	for {
		if _, exists := b.subs[id]; !exists {
			break
		}
		m.seq++
		id = fmt.Sprintf("%s-dup-%d", baseID, m.seq)
	}
	ch := make(chan []byte, defaultSubBuf)
	if len(b.ring) > 0 {
		replay := make([]byte, len(b.ring))
		copy(replay, b.ring)
		ch <- replay
	}
	sub := &Subscriber{ID: id, Observer: observer, Ch: ch, done: make(chan struct{}), bus: b, mgr: m, key: key}
	b.subs[id] = sub
	b.mu.Unlock()
	m.mu.Unlock()
	return sub, nil
}

func (b *nodeBus) isClosed() bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.closed
}

func (m *Manager) unsubscribe(key, subID string) {
	m.mu.Lock()
	b := m.buses[key]
	if b == nil {
		m.mu.Unlock()
		return
	}
	b.mu.Lock()
	var removed *Subscriber
	if sub, ok := b.subs[subID]; ok {
		delete(b.subs, subID)
		removed = sub
	}
	empty := len(b.subs) == 0
	b.mu.Unlock()
	if removed != nil {
		removed.markDone()
	}
	if empty {
		delete(m.buses, key)
		m.mu.Unlock()
		b.closeAll()
		return
	}
	m.mu.Unlock()
}

// ActiveNodes returns count of active shared upstream console buses.
func (m *Manager) ActiveNodes() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return len(m.buses)
}

// CloseAll shuts down every open bus cleanly on daemon exit.
func (m *Manager) CloseAll() {
	m.mu.Lock()
	all := make([]*nodeBus, 0, len(m.buses))
	for _, b := range m.buses {
		all = append(all, b)
	}
	m.buses = make(map[string]*nodeBus)
	m.mu.Unlock()
	for _, b := range all {
		b.closeAll()
	}
}
