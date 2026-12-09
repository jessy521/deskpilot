package hub

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
)

// A phone sending a large message (a voice clip) must not get its connection closed.
// Regression: the phone socket used the library's 32 KB default limit.
func TestPhoneCanSendLargeMessages(t *testing.T) {
	h := New(nil)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ws, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		h.Serve(r.Context(), ws, "dev-1", Phone)
	}))
	defer srv.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	c, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(srv.URL, "http"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer c.CloseNow()

	big := strings.Repeat("a", 300_000) // ~10 s of 16 kHz audio, base64'd and encrypted
	msg, _ := json.Marshal(map[string]any{"v": 1, "type": "ping", "id": "x", "ts": 0,
		"payload": map[string]string{"pad": big}})
	if err := c.Write(ctx, websocket.MessageText, msg); err != nil {
		t.Fatal(err)
	}
	// The hub answers ping with pong only if it read the whole message (it sends device.status first).
	for i := 0; i < 3; i++ {
		_, data, err := c.Read(ctx)
		if err != nil {
			t.Fatalf("connection dropped after a large message: %v", err)
		}
		if strings.Contains(string(data), `"pong"`) {
			return
		}
	}
	t.Fatal("no pong after a large message")
}

// The laptop learns when a phone app connects and disconnects (a count only, never content).
func TestLaptopSeesPhonePresence(t *testing.T) {
	h := New(nil)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ws, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		role := Phone
		if r.URL.Path == "/desktop" {
			role = Desktop
		}
		h.Serve(r.Context(), ws, "dev-1", role)
	}))
	defer srv.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	base := "ws" + strings.TrimPrefix(srv.URL, "http")
	laptop, _, err := websocket.Dial(ctx, base+"/desktop", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer laptop.CloseNow()
	next := func(want string) {
		for {
			_, data, err := laptop.Read(ctx)
			if err != nil {
				t.Fatalf("waiting for %s: %v", want, err)
			}
			if strings.Contains(string(data), want) {
				return
			}
		}
	}
	next(`"count":0`)
	phone, _, err := websocket.Dial(ctx, base+"/phone", nil)
	if err != nil {
		t.Fatal(err)
	}
	next(`"count":1`)
	phone.Close(websocket.StatusNormalClosure, "")
	next(`"count":0`)
}

// A laptop that goes to sleep stops answering pings but never closes its socket. It must be marked
// offline (and phones told) instead of looking online forever. Regression: a failed ping only stopped
// the write loop, so the read side kept the laptop registered.
func TestSilentLaptopGoesOffline(t *testing.T) {
	PingEvery, PingTimeout = 100*time.Millisecond, 200*time.Millisecond
	defer func() { PingEvery, PingTimeout = 15*time.Second, 10*time.Second }()
	h := New(nil)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ws, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		h.Serve(r.Context(), ws, "dev-1", Desktop)
	}))
	defer srv.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	// never reads, so it never answers pings: like a sleeping Mac
	laptop, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(srv.URL, "http"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer laptop.CloseNow()
	deadline := time.Now().Add(3 * time.Second)
	for !h.Online("dev-1") && time.Now().Before(deadline) {
		time.Sleep(10 * time.Millisecond)
	}
	if !h.Online("dev-1") {
		t.Fatal("laptop never registered")
	}
	for h.Online("dev-1") && time.Now().Before(deadline) {
		time.Sleep(20 * time.Millisecond)
	}
	if h.Online("dev-1") {
		t.Fatal("a laptop that stopped answering pings is still online")
	}
}

// Removing a laptop from the account drops its live connection with StatusRemoved.
func TestRemoveClosesTheLaptop(t *testing.T) {
	h := New(nil)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ws, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		h.Serve(r.Context(), ws, "dev-1", Desktop)
	}))
	defer srv.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	laptop, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(srv.URL, "http"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer laptop.CloseNow()
	for !h.Online("dev-1") {
		time.Sleep(10 * time.Millisecond)
	}
	h.Remove("dev-1")
	for {
		if _, _, err := laptop.Read(ctx); err != nil {
			if websocket.CloseStatus(err) != StatusRemoved {
				t.Fatalf("closed with %v, want StatusRemoved", err)
			}
			return
		}
	}
}

// wakeHarness serves the hub on /desktop and /phone for one device and dials sockets to it.
type wakeHarness struct {
	t    *testing.T
	h    *Hub
	base string
	ctx  context.Context
}

func newWakeHarness(t *testing.T, expiry time.Duration) *wakeHarness {
	h := New(nil)
	h.expiry = expiry
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ws, err := websocket.Accept(w, r, nil)
		if err != nil {
			return
		}
		role := Phone
		if r.URL.Path == "/desktop" {
			role = Desktop
		}
		h.Serve(r.Context(), ws, "dev-1", role)
	}))
	t.Cleanup(srv.Close)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	t.Cleanup(cancel)
	return &wakeHarness{t, h, "ws" + strings.TrimPrefix(srv.URL, "http"), ctx}
}

func (w *wakeHarness) dial(path string) *websocket.Conn {
	c, _, err := websocket.Dial(w.ctx, w.base+path, nil)
	if err != nil {
		w.t.Fatal(err)
	}
	w.t.Cleanup(func() { c.CloseNow() })
	return c
}

func (w *wakeHarness) send(c *websocket.Conn, typ, payload string) {
	msg := `{"v":1,"type":"` + typ + `","id":"x","ts":0,"payload":` + payload + `}`
	if err := c.Write(w.ctx, websocket.MessageText, []byte(msg)); err != nil {
		w.t.Fatal(err)
	}
}

// next reads until a message containing every one of want arrives.
func (w *wakeHarness) next(c *websocket.Conn, want ...string) {
	w.t.Helper()
	for {
		_, data, err := c.Read(w.ctx)
		if err != nil {
			w.t.Fatalf("waiting for %v: %v", want, err)
		}
		ok := true
		for _, s := range want {
			ok = ok && strings.Contains(string(data), s)
		}
		if ok {
			return
		}
	}
}

func (w *wakeHarness) until(cond func() bool, what string) {
	w.t.Helper()
	for deadline := time.Now().Add(3 * time.Second); !cond(); time.Sleep(10 * time.Millisecond) {
		if time.Now().After(deadline) {
			w.t.Fatal(what)
		}
	}
}

// A laptop that says it is going to sleep shows as asleep (not offline) once its socket drops, and a
// phone's wake request reaches it the next time it checks in during a dark wake.
func TestWakeWaitsForTheNextCheckIn(t *testing.T) {
	w := newWakeHarness(t, WakeExpiry)
	phone := w.dial("/phone")
	laptop := w.dial("/desktop")
	w.next(phone, `"online":true`)
	w.send(laptop, "presence", `{"state":"asleep"}`)
	w.next(phone, `"asleep":true`, `"online":false`)
	laptop.CloseNow() // asleep: the connection dies
	w.until(func() bool { return !w.h.Online("dev-1") }, "laptop still registered")
	if st := w.h.Status("dev-1"); !st.Asleep || st.Online || st.Since == 0 {
		t.Fatalf("status after sleeping = %+v", st)
	}

	w.send(phone, "wake", `{}`)
	w.next(phone, `"wake_at":1`) // unix ms, starts with 1 until 2033

	laptop = w.dial("/desktop") // dark wake: it reconnects and says it is still asleep
	w.send(laptop, "presence", `{"state":"asleep"}`)
	w.next(laptop, `"type":"wake"`)
	w.send(laptop, "presence", `{"state":"awake"}`)
	w.next(phone, `"online":true`, `"asleep":false`)
	if st := w.h.Status("dev-1"); st.WakeAt != 0 || st.Asleep {
		t.Fatalf("status after waking = %+v", st)
	}
}

// A laptop connected during a dark wake gets the wake request at once and doesn't look online meanwhile.
func TestWakeGoesStraightToAConnectedLaptop(t *testing.T) {
	w := newWakeHarness(t, WakeExpiry)
	laptop := w.dial("/desktop")
	w.send(laptop, "presence", `{"state":"asleep"}`)
	w.until(func() bool { return w.h.Status("dev-1").Asleep }, "never asleep")
	if w.h.Status("dev-1").Online {
		t.Fatal("a laptop in a dark wake reads as online")
	}
	phone := w.dial("/phone")
	w.send(phone, "wake", `{}`)
	w.next(laptop, `"type":"wake"`)
}

// Nothing will ever collect a wake request for a laptop that disconnected without a sleep notice.
func TestWakeForAnOfflineLaptopFails(t *testing.T) {
	w := newWakeHarness(t, WakeExpiry)
	phone := w.dial("/phone")
	w.send(phone, "wake", `{}`)
	w.next(phone, `"device_offline"`)
}

// A wake request older than WakeExpiry is dropped: the laptop isn't woken hours later by surprise.
func TestWakeRequestExpires(t *testing.T) {
	w := newWakeHarness(t, 50*time.Millisecond)
	laptop := w.dial("/desktop")
	w.send(laptop, "presence", `{"state":"asleep"}`)
	w.until(func() bool { return w.h.Status("dev-1").Asleep }, "never asleep")
	laptop.CloseNow()
	w.until(func() bool { return !w.h.Online("dev-1") }, "laptop still registered")
	phone := w.dial("/phone")
	w.send(phone, "wake", `{}`)
	w.until(func() bool { return w.h.Status("dev-1").WakeAt != 0 }, "wake never recorded")
	time.Sleep(80 * time.Millisecond)
	if w.h.Status("dev-1").WakeAt != 0 {
		t.Fatal("expired wake request still pending")
	}
	laptop = w.dial("/desktop")
	w.send(laptop, "ping", `{}`)
	for {
		_, data, err := laptop.Read(w.ctx)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(string(data), `"type":"wake"`) {
			t.Fatal("expired wake request was delivered")
		}
		if strings.Contains(string(data), `"pong"`) {
			return
		}
	}
}
