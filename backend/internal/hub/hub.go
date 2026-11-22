// Package hub routes protocol envelopes between one desktop and its phones.
package hub

import (
	"context"
	"encoding/json"
	"log/slog"
	"sync"
	"time"

	"github.com/coder/websocket"
)

// Envelope mirrors protocol/schemas/envelope.schema.json.
type Envelope struct {
	V         int             `json:"v"`
	Type      string          `json:"type"`
	ID        string          `json:"id"`
	TS        int64           `json:"ts"`
	SessionID string          `json:"session_id,omitempty"`
	Payload   json.RawMessage `json:"payload"`
}

// Which message types each side may send.
// Everything between a phone and its laptop is end-to-end encrypted (`e2ee.msg`); the backend relays
// ciphertext and never sees what's inside. Nothing else is accepted, so there is no unencrypted path.
// `e2ee.reject` tells a phone its key isn't known to the laptop (e.g. it was removed): no content.
var phoneAllowed = map[string]bool{"e2ee.msg": true, "ping": true}
var desktopAllowed = map[string]bool{"e2ee.msg": true, "e2ee.reject": true, "ping": true, "pong": true}

type Role int

const (
	Phone Role = iota
	Desktop
)

type Conn struct {
	ws       *websocket.Conn
	deviceID string
	role     Role
	send     chan []byte
}

type Hub struct {
	mu       sync.RWMutex
	desktops map[string]*Conn
	phones   map[string]map[*Conn]struct{}
	onSeen   func(deviceID string)
}

func New(onSeen func(string)) *Hub {
	return &Hub{
		desktops: map[string]*Conn{},
		phones:   map[string]map[*Conn]struct{}{},
		onSeen:   onSeen,
	}
}

func (h *Hub) Online(deviceID string) bool {
	h.mu.RLock()
	defer h.mu.RUnlock()
	_, ok := h.desktops[deviceID]
	return ok
}

// Serve runs a connection until it closes. Blocks.
// MaxMessageBytes caps one incoming message. Voice clips (about 32 KB per second of audio, sent
// inside encrypted envelopes) are by far the largest; the library default (32 KB) silently closed
// phone connections on anything longer than a second.
const MaxMessageBytes = 4 << 20

func (h *Hub) Serve(ctx context.Context, ws *websocket.Conn, deviceID string, role Role) {
	ws.SetReadLimit(MaxMessageBytes) // both phones and desktops
	c := &Conn{ws: ws, deviceID: deviceID, role: role, send: make(chan []byte, 64)}
	h.register(c)
	defer h.unregister(c)

	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	go h.writeLoop(ctx, c)

	for {
		_, data, err := ws.Read(ctx)
		if err != nil {
			return
		}
		var env Envelope
		if err := json.Unmarshal(data, &env); err != nil || env.V != 1 {
			continue
		}
		allowed := phoneAllowed
		if role == Desktop {
			allowed = desktopAllowed
			if h.onSeen != nil {
				h.onSeen(deviceID)
			}
		}
		if !allowed[env.Type] {
			slog.Warn("dropped message", "type", env.Type, "role", role)
			continue
		}
		if env.Type == "ping" {
			c.enqueue(mustJSON(Envelope{V: 1, Type: "pong", ID: env.ID, TS: now(), Payload: json.RawMessage("{}")}))
			continue
		}
		h.route(c, data)
	}
}

func (h *Hub) route(from *Conn, data []byte) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	if from.role == Phone {
		if d, ok := h.desktops[from.deviceID]; ok {
			d.enqueue(data)
		} else {
			from.enqueue(mustJSON(errorEnv("device_offline", "laptop is offline")))
		}
		return
	}
	for p := range h.phones[from.deviceID] {
		p.enqueue(data)
	}
}

func (h *Hub) register(c *Conn) {
	h.mu.Lock()
	if c.role == Desktop {
		if old, ok := h.desktops[c.deviceID]; ok {
			_ = old.ws.Close(websocket.StatusPolicyViolation, "replaced by new connection")
		}
		h.desktops[c.deviceID] = c
	} else {
		if h.phones[c.deviceID] == nil {
			h.phones[c.deviceID] = map[*Conn]struct{}{}
		}
		h.phones[c.deviceID][c] = struct{}{}
	}
	online := h.desktops[c.deviceID] != nil
	h.mu.Unlock()
	h.broadcastStatus(c.deviceID, online)
	h.phonePresence(c.deviceID)
}

func (h *Hub) unregister(c *Conn) {
	h.mu.Lock()
	if c.role == Desktop {
		if h.desktops[c.deviceID] == c {
			delete(h.desktops, c.deviceID)
		}
	} else {
		delete(h.phones[c.deviceID], c)
	}
	online := h.desktops[c.deviceID] != nil
	h.mu.Unlock()
	if c.role == Desktop {
		h.broadcastStatus(c.deviceID, online)
	} else {
		h.phonePresence(c.deviceID)
	}
}

// StatusRemoved closes a laptop's connection when it was removed from its account; it then gets 401
// on reconnect and knows it's no longer paired.
const StatusRemoved websocket.StatusCode = 4001

// Remove drops every connection for a device that was just removed from its account.
func (h *Hub) Remove(deviceID string) {
	h.mu.RLock()
	conns := []*Conn{}
	if d := h.desktops[deviceID]; d != nil {
		conns = append(conns, d)
	}
	for p := range h.phones[deviceID] {
		conns = append(conns, p)
	}
	h.mu.RUnlock()
	for _, c := range conns {
		// in the background: Close waits for the other side's reply, which the read loop handles
		go func(c *Conn) { _ = c.ws.Close(StatusRemoved, "removed from account") }(c)
	}
}

// phonePresence tells the laptop how many phone apps are connected to it right now (no content, just a
// count) so it can show "iPhone connected" in its menu bar.
func (h *Hub) phonePresence(deviceID string) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	d := h.desktops[deviceID]
	if d == nil {
		return
	}
	p, _ := json.Marshal(map[string]any{"count": len(h.phones[deviceID])})
	d.enqueue(mustJSON(Envelope{V: 1, Type: "phones.online", ID: deviceID, TS: now(), Payload: p}))
}

func (h *Hub) broadcastStatus(deviceID string, online bool) {
	p, _ := json.Marshal(map[string]any{"device_id": deviceID, "online": online})
	msg := mustJSON(Envelope{V: 1, Type: "device.status", ID: deviceID, TS: now(), Payload: p})
	h.mu.RLock()
	defer h.mu.RUnlock()
	for c := range h.phones[deviceID] {
		c.enqueue(msg)
	}
}

// How often each connection is pinged, and how long it has to answer. A laptop that goes to sleep stops
// answering without closing its socket; failing the ping closes it, so phones see "offline" within
// ~PingEvery+PingTimeout instead of a laptop that looks online but never replies.
var (
	PingEvery   = 15 * time.Second
	PingTimeout = 10 * time.Second
)

func (h *Hub) writeLoop(ctx context.Context, c *Conn) {
	ticker := time.NewTicker(PingEvery)
	defer ticker.Stop()
	// Whatever ends this loop (failed write, failed ping) must end the connection too: otherwise the read
	// side keeps waiting on a dead socket and the laptop stays "online" forever.
	defer c.ws.CloseNow()
	for {
		select {
		case <-ctx.Done():
			return
		case msg := <-c.send:
			wctx, cancel := context.WithTimeout(ctx, 10*time.Second)
			err := c.ws.Write(wctx, websocket.MessageText, msg)
			cancel()
			if err != nil {
				return
			}
		case <-ticker.C:
			pctx, cancel := context.WithTimeout(ctx, PingTimeout)
			err := c.ws.Ping(pctx)
			cancel()
			if err != nil {
				return
			}
		}
	}
}

func (c *Conn) enqueue(b []byte) {
	select {
	case c.send <- b:
	default:
		slog.Warn("send buffer full, dropping", "device", c.deviceID)
	}
}

func errorEnv(code, msg string) Envelope {
	p, _ := json.Marshal(map[string]string{"code": code, "message": msg})
	return Envelope{V: 1, Type: "error", ID: code, TS: now(), Payload: p}
}

func mustJSON(v any) []byte { b, _ := json.Marshal(v); return b }
func now() int64            { return time.Now().UnixMilli() }
