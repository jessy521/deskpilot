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
