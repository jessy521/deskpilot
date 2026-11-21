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
// e2ee.* carry end-to-end encrypted traffic and key setup; the backend relays them without keys.
var phoneAllowed = map[string]bool{
	"chat.user": true, "agent.cancel": true, "approval.response": true,
	"stream.start": true, "stream.stop": true, "ping": true,
	"e2ee.hello": true, "e2ee.msg": true,
	"system.lock": true, "system.wake": true, "system.status": true,
	"voice.transcribe": true,
}
var desktopAllowed = map[string]bool{
	"chat.agent.delta": true, "chat.agent.done": true, "agent.status": true,
	"tool.call": true, "tool.result": true, "approval.request": true,
	"pong": true, "error": true, "ping": true,
	"e2ee.offer": true, "e2ee.key": true, "e2ee.denied": true, "e2ee.msg": true,
	"system.status": true, "voice.text": true,
}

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
	}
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

func (h *Hub) writeLoop(ctx context.Context, c *Conn) {
	ticker := time.NewTicker(25 * time.Second)
	defer ticker.Stop()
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
			pctx, cancel := context.WithTimeout(ctx, 10*time.Second)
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
