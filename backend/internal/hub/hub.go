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
// `presence` (laptop: "asleep"/"awake") and `wake` (phone: wake the laptop) carry no content either.
var phoneAllowed = map[string]bool{"e2ee.msg": true, "ping": true, "wake": true}
var desktopAllowed = map[string]bool{"e2ee.msg": true, "e2ee.reject": true, "ping": true, "pong": true,
	"presence": true, "guest.close": true}

// A guest (someone invited for one session, no account) may introduce itself (`guest.join`: its public key and
// a MAC only the invite's secret can make) and then talk end-to-end encrypted, nothing else. The hub stamps the
// invite id on everything a guest sends, so the computer knows which invite it came on; the computer's messages
// for a guest carry that invite id and reach only that guest.
var guestAllowed = map[string]bool{"e2ee.msg": true, "ping": true, "guest.join": true}

// WakeExpiry is how long a phone's wake request waits for a sleeping laptop to check in. A Mac asleep
// on battery checks in every minute or two at first, then every 15-30 minutes.
const WakeExpiry = 30 * time.Minute

// sleepState is what the hub knows about a laptop that said it was going to sleep.
type sleepState struct {
	since  time.Time // when it went to sleep
	wakeAt time.Time // when a phone asked to wake it; zero = no request
}

// Status is a laptop's state as phones see it.
type Status struct {
	Online bool  `json:"online"`            // connected and awake
	Asleep bool  `json:"asleep"`            // said it was going to sleep and hasn't woken fully since
	Since  int64 `json:"since,omitempty"`   // unix ms it went to sleep
	WakeAt int64 `json:"wake_at,omitempty"` // unix ms a phone asked to wake it (pending)
}

type Role int

const (
	Phone Role = iota
	Desktop
	Guest
)

type Conn struct {
	ws       *websocket.Conn
	deviceID string
	role     Role
	invite   string // guests: the invite they came in on
	send     chan []byte
}

type Hub struct {
	mu       sync.RWMutex
	desktops map[string]*Conn
	phones   map[string]map[*Conn]struct{}
	guests   map[string]map[string]*Conn // device -> invite -> the guest connected on it
	sleeping map[string]*sleepState
	onSeen   func(deviceID string)
	expiry   time.Duration // WakeExpiry; shorter in tests
}

func New(onSeen func(string)) *Hub {
	return &Hub{
		desktops: map[string]*Conn{},
		phones:   map[string]map[*Conn]struct{}{},
		guests:   map[string]map[string]*Conn{},
		sleeping: map[string]*sleepState{},
		onSeen:   onSeen,
		expiry:   WakeExpiry,
	}
}

func (h *Hub) Online(deviceID string) bool {
	h.mu.RLock()
	defer h.mu.RUnlock()
	_, ok := h.desktops[deviceID]
	return ok
}

// Status reports whether a laptop is online, asleep, and whether a wake request is waiting for it.
func (h *Hub) Status(deviceID string) Status {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.statusLocked(deviceID)
}

func (h *Hub) statusLocked(deviceID string) Status {
	st := Status{}
	if s := h.sleeping[deviceID]; s != nil {
		st.Asleep, st.Since = true, s.since.UnixMilli()
		if !s.wakeAt.IsZero() && time.Since(s.wakeAt) < h.expiry {
			st.WakeAt = s.wakeAt.UnixMilli()
		}
	}
	// a laptop connected during a dark wake (screen off, back to sleep in under a minute) is not online
	st.Online = h.desktops[deviceID] != nil && !st.Asleep
	return st
}

// Serve runs a connection until it closes. Blocks.
// MaxMessageBytes caps one incoming message. Voice clips (about 32 KB per second of audio, sent
// inside encrypted envelopes) are by far the largest; the library default (32 KB) silently closed
// phone connections on anything longer than a second.
const MaxMessageBytes = 4 << 20

func (h *Hub) Serve(ctx context.Context, ws *websocket.Conn, deviceID string, role Role) {
	h.serve(ctx, &Conn{ws: ws, deviceID: deviceID, role: role, send: make(chan []byte, 64)})
}

// GuestBusy says whether a guest is connected on an invite now (the server refuses a second one).
func (h *Hub) GuestBusy(deviceID, invite string) bool {
	h.mu.RLock()
	defer h.mu.RUnlock()
	return h.guests[deviceID][invite] != nil
}

// ServeGuest runs a guest's connection (see guestAllowed) until it or its invite closes. Blocks.
func (h *Hub) ServeGuest(ctx context.Context, ws *websocket.Conn, deviceID, invite string) {
	h.serve(ctx, &Conn{ws: ws, deviceID: deviceID, role: Guest, invite: invite, send: make(chan []byte, 64)})
}

// CloseGuest ends the guest connected on an invite, if any (the invite was stopped or deleted).
func (h *Hub) CloseGuest(deviceID, invite string) {
	h.mu.RLock()
	c := h.guests[deviceID][invite]
	h.mu.RUnlock()
	if c != nil {
		go func() { _ = c.ws.Close(websocket.StatusNormalClosure, "the invite ended") }()
	}
}

func (h *Hub) serve(ctx context.Context, c *Conn) {
	ws, deviceID, role := c.ws, c.deviceID, c.role
	ws.SetReadLimit(MaxMessageBytes) // phones, guests and desktops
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
		if role == Guest {
			allowed = guestAllowed
		}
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
		switch env.Type {
		case "ping":
			c.enqueue(mustJSON(Envelope{V: 1, Type: "pong", ID: env.ID, TS: now(), Payload: json.RawMessage("{}")}))
			continue
		case "presence":
			var p struct {
				State string `json:"state"`
			}
			_ = json.Unmarshal(env.Payload, &p)
			h.presence(deviceID, p.State)
			continue
		case "wake":
			h.wake(c)
			continue
		case "guest.close":
			var p struct {
				Invite string `json:"invite"`
			}
			_ = json.Unmarshal(env.Payload, &p)
			h.CloseGuest(deviceID, p.Invite)
			continue
		}
		if role == Guest {
			data = stampInvite(env, c.invite) // the computer must know which invite this came on
		}
		h.route(c, data)
	}
}

// stampInvite sets payload.invite on a guest's envelope (overwriting anything the guest put there).
func stampInvite(env Envelope, invite string) []byte {
	p := map[string]json.RawMessage{}
	_ = json.Unmarshal(env.Payload, &p)
	p["invite"], _ = json.Marshal(invite)
	env.Payload, _ = json.Marshal(p)
	return mustJSON(env)
}

// inviteOf reads payload.invite from a desktop's envelope: "" means "for the phones".
func inviteOf(data []byte) string {
	var env struct {
		Payload struct {
			Invite string `json:"invite"`
		} `json:"payload"`
	}
	_ = json.Unmarshal(data, &env)
	return env.Payload.Invite
}

func (h *Hub) route(from *Conn, data []byte) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	if from.role == Phone || from.role == Guest {
		if d, ok := h.desktops[from.deviceID]; ok {
			d.enqueue(data)
		} else {
			from.enqueue(mustJSON(errorEnv("device_offline", "laptop is offline")))
		}
		return
	}
	if invite := inviteOf(data); invite != "" { // for one guest only
		if g := h.guests[from.deviceID][invite]; g != nil {
			g.enqueue(data)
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
	} else if c.role == Guest {
		if h.guests[c.deviceID] == nil {
			h.guests[c.deviceID] = map[string]*Conn{}
		}
		if old := h.guests[c.deviceID][c.invite]; old != nil { // checked before accepting; only a race gets here
			_ = old.ws.Close(websocket.StatusPolicyViolation, "replaced by new connection")
		}
		h.guests[c.deviceID][c.invite] = c
	} else {
		if h.phones[c.deviceID] == nil {
			h.phones[c.deviceID] = map[*Conn]struct{}{}
		}
		h.phones[c.deviceID][c] = struct{}{}
	}
	if c.role == Desktop {
		// a sleeping laptop checking in during a dark wake: hand it the phone's wake request
		if s := h.sleeping[c.deviceID]; s != nil && !s.wakeAt.IsZero() && time.Since(s.wakeAt) < h.expiry {
			c.enqueue(wakeEnv())
		}
	}
	h.mu.Unlock()
	if c.role == Guest {
		h.guestStatus(c, true)
		return
	}
	h.broadcastStatus(c.deviceID)
	h.phonePresence(c.deviceID)
}

// guestStatus tells a guest whether the computer is online, and the computer when a guest leaves (no content).
func (h *Hub) guestStatus(g *Conn, joined bool) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	if joined {
		st := h.statusLocked(g.deviceID)
		p, _ := json.Marshal(map[string]any{"online": st.Online, "asleep": st.Asleep})
		g.enqueue(mustJSON(Envelope{V: 1, Type: "device.status", ID: g.deviceID, TS: now(), Payload: p}))
		return
	}
	if d := h.desktops[g.deviceID]; d != nil {
		p, _ := json.Marshal(map[string]string{"invite": g.invite})
		d.enqueue(mustJSON(Envelope{V: 1, Type: "guest.left", ID: g.invite, TS: now(), Payload: p}))
	}
}

func (h *Hub) unregister(c *Conn) {
	h.mu.Lock()
	if c.role == Desktop {
		if h.desktops[c.deviceID] == c {
			delete(h.desktops, c.deviceID)
		}
	} else if c.role == Guest {
		if h.guests[c.deviceID][c.invite] == c {
			delete(h.guests[c.deviceID], c.invite)
		}
	} else {
		delete(h.phones[c.deviceID], c)
	}
	h.mu.Unlock()
	if c.role == Guest {
		h.guestStatus(c, false)
		return
	}
	if c.role == Desktop {
		h.broadcastStatus(c.deviceID)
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
	for _, g := range h.guests[deviceID] {
		conns = append(conns, g)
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

// presence records a laptop saying it is going to sleep ("asleep", also repeated whenever it connects
// during a dark wake) or that it is fully awake again ("awake", which also ends any wake request).
func (h *Hub) presence(deviceID, state string) {
	h.mu.Lock()
	switch state {
	case "asleep":
		if h.sleeping[deviceID] == nil {
			h.sleeping[deviceID] = &sleepState{since: time.Now()}
		}
	case "awake":
		delete(h.sleeping, deviceID)
	default:
		h.mu.Unlock()
		return
	}
	h.mu.Unlock()
	h.broadcastStatus(deviceID)
}

// wake handles a phone asking to wake its laptop: sent now if the laptop is connected (awake or in a dark
// wake), and also remembered while it sleeps so it gets it at its next check-in.
func (h *Hub) wake(from *Conn) {
	h.mu.Lock()
	id := from.deviceID
	d := h.desktops[id]
	if d != nil {
		d.enqueue(wakeEnv())
	}
	s := h.sleeping[id]
	if s != nil {
		s.wakeAt = time.Now()
	}
	h.mu.Unlock()
	if d == nil && s == nil {
		// no sleep notice: shut down, no internet, or the app isn't running. Nothing will collect it.
		from.enqueue(mustJSON(errorEnv("device_offline", "laptop is offline")))
		return
	}
	h.broadcastStatus(id)
}

func wakeEnv() []byte {
	return mustJSON(Envelope{V: 1, Type: "wake", ID: "wake", TS: now(), Payload: json.RawMessage("{}")})
}

func (h *Hub) broadcastStatus(deviceID string) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	st := h.statusLocked(deviceID)
	p, _ := json.Marshal(map[string]any{"device_id": deviceID, "online": st.Online, "asleep": st.Asleep,
		"since": st.Since, "wake_at": st.WakeAt})
	msg := mustJSON(Envelope{V: 1, Type: "device.status", ID: deviceID, TS: now(), Payload: p})
	for c := range h.phones[deviceID] {
		c.enqueue(msg)
	}
	for _, g := range h.guests[deviceID] { // online/offline only (no sleep details, no wake)
		g.enqueue(msg)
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
