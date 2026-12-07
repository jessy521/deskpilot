package httpapi

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"

	"github.com/jessy/deskpilot/backend/internal/store"
)

// a paired computer (device token) on a test server, plus the user's token
func pairedComputer(t *testing.T) (srv *httptest.Server, userTok, deviceTok, deviceID string) {
	t.Helper()
	srv = newServer(t)
	userTok = signUp(t, srv, "jess@example.com")
	claim, deviceTok := "claim", "device-token-123"
	_, out := call(t, srv, "POST", "/api/pairing/offer", "", map[string]string{
		"token_hash": store.HashToken(claim), "device_token_hash": store.HashToken(deviceTok), "name": "Mac", "os": "darwin"})
	_, out = call(t, srv, "POST", "/api/pairing/claim", userTok, map[string]any{"offer_id": out["offer_id"], "token": claim,
		"phone": map[string]string{"pub": "cA==", "name": "iPhone", "mac": "bQ=="}})
	return srv, userTok, deviceTok, out["device_id"].(string)
}

// a test connection: every message it receives goes into a queue (a read that times out would close the socket)
type testConn struct {
	*websocket.Conn
	in chan map[string]any
}

func dialWS(t *testing.T, url string, header http.Header) *testConn {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	c, _, err := websocket.Dial(ctx, url, &websocket.DialOptions{HTTPHeader: header})
	if err != nil {
		t.Fatalf("dial %s: %v", url, err)
	}
	tc := &testConn{c, make(chan map[string]any, 64)}
	go func() {
		for {
			_, data, err := c.Read(context.Background())
			if err != nil {
				close(tc.in)
				return
			}
			var env map[string]any
			_ = json.Unmarshal(data, &env)
			tc.in <- env
		}
	}()
	t.Cleanup(func() { c.CloseNow() })
	return tc
}

func send(t *testing.T, c *testConn, typ string, payload any) {
	t.Helper()
	p, _ := json.Marshal(payload)
	b, _ := json.Marshal(map[string]any{"v": 1, "type": typ, "id": "x", "ts": 1, "payload": json.RawMessage(p)})
	if err := c.Write(context.Background(), websocket.MessageText, b); err != nil {
		t.Fatal(err)
	}
}

// next message of a given type (others skipped), or fail after a timeout
func next(t *testing.T, c *testConn, typ string) map[string]any {
	t.Helper()
	deadline := time.After(2 * time.Second)
	for {
		select {
		case env, ok := <-c.in:
			if !ok {
				t.Fatalf("connection closed while waiting for %s", typ)
			}
			if env["type"] == typ {
				return env["payload"].(map[string]any)
			}
		case <-deadline:
			t.Fatalf("no %s", typ)
		}
	}
}

// nothing of a type arrives within a short while
func none(t *testing.T, c *testConn, typ string) {
	t.Helper()
	deadline := time.After(300 * time.Millisecond)
	for {
		select {
		case env, ok := <-c.in:
			if ok && env["type"] == typ {
				t.Fatalf("unexpected %s: %v", typ, env)
			}
			if !ok {
				return
			}
		case <-deadline:
			return
		}
	}
}

func TestInviteGuestFlow(t *testing.T) {
	srv, userTok, deviceTok, deviceID := pairedComputer(t)
	ws := "ws" + strings.TrimPrefix(srv.URL, "http")
	guestTok := "guest-token-abc"
	inv := "inv-0123456789abcdef"
	srvCall := func(method, path, tok string, body any) (int, map[string]any) {
		return call(t, srv, method, path, tok, body)
	}

	// only the computer makes invites, and only up to 4 hours
	if code, _ := srvCall("POST", "/api/invites", userTok, map[string]any{"id": inv, "token_hash": store.HashToken(guestTok),
		"expires_at": time.Now().Add(time.Hour).Unix()}); code != 401 {
		t.Fatalf("a user token made an invite: %d", code)
	}
	if code, _ := srvCall("POST", "/api/invites", deviceTok, map[string]any{"id": inv, "token_hash": store.HashToken(guestTok),
		"expires_at": time.Now().Add(9 * time.Hour).Unix()}); code != 400 {
		t.Fatalf("a 9-hour invite was accepted: %d", code)
	}
	if code, out := srvCall("POST", "/api/invites", deviceTok, map[string]any{"id": inv, "token_hash": store.HashToken(guestTok),
		"expires_at": time.Now().Add(time.Hour).Unix()}); code != 200 {
		t.Fatalf("create invite: %d %v", code, out)
	}

	computer := dialWS(t, ws+"/ws/device", http.Header{"Authorization": {"Bearer " + deviceTok}})
	phone := dialWS(t, ws+"/ws/phone?device_id="+deviceID+"&token="+userTok, nil)

	// a wrong token gets nowhere
	if _, _, err := websocket.Dial(context.Background(), ws+"/ws/guest?invite="+inv+"&token=wrong", nil); err == nil {
		t.Fatal("a wrong guest token was let in")
	}
	guest := dialWS(t, ws+"/ws/guest?invite="+inv+"&token="+guestTok, nil)
	if st := next(t, guest, "device.status"); st["online"] != true {
		t.Fatalf("guest wasn't told the computer is online: %v", st)
	}

	// the guest introduces itself; the computer gets it with the invite stamped on (the guest can't fake it)
	send(t, guest, "guest.join", map[string]any{"pub": "Z3Vlc3Q=", "name": "Ankit", "mac": "bWFj", "invite": "someone-else"})
	got := next(t, computer, "guest.join")
	if got["invite"] != inv || got["name"] != "Ankit" {
		t.Fatalf("computer got %v", got)
	}
	// the guest may not use the phone-only messages
	send(t, guest, "wake", map[string]any{})
	none(t, computer, "wake")

	// the computer's message for this invite reaches the guest only, not the phone
	send(t, computer, "e2ee.msg", map[string]any{"to": "g1", "c": "c2VjcmV0", "invite": inv})
	if m := next(t, guest, "e2ee.msg"); m["c"] != "c2VjcmV0" {
		t.Fatalf("guest got %v", m)
	}
	none(t, phone, "e2ee.msg")
	// and the computer's messages for the phones don't reach the guest
	send(t, computer, "e2ee.msg", map[string]any{"to": "p1", "c": "Zm9yLXBob25l"})
	next(t, phone, "e2ee.msg")
	none(t, guest, "e2ee.msg")

	// one guest per invite at a time
	if _, _, err := websocket.Dial(context.Background(), ws+"/ws/guest?invite="+inv+"&token="+guestTok, nil); err == nil {
		t.Fatal("a second guest joined the same invite")
	}

	// a guest LiveKit token only with the right guest token (503 here: LiveKit isn't configured in tests)
	if code, _ := srvCall("POST", "/api/guest/livekit/token", "", map[string]string{"invite": inv, "token": "wrong"}); code != 404 {
		t.Fatalf("livekit token with a wrong guest token: %d", code)
	}
	if code, _ := srvCall("POST", "/api/guest/livekit/token", "", map[string]string{"invite": inv, "token": guestTok}); code != 503 {
		t.Fatalf("livekit token: %d", code)
	}

	// deleting the invite ends the guest's connection, and the computer hears the guest left
	if code, _ := srvCall("DELETE", "/api/invites/"+inv, deviceTok, nil); code != 204 {
		t.Fatalf("delete invite: %d", code)
	}
	if left := next(t, computer, "guest.left"); left["invite"] != inv {
		t.Fatalf("guest.left: %v", left)
	}
	if _, _, err := websocket.Dial(context.Background(), ws+"/ws/guest?invite="+inv+"&token="+guestTok, nil); err == nil {
		t.Fatal("joined a deleted invite")
	}
}

func TestExpiredInviteRefused(t *testing.T) {
	srv, _, deviceTok, _ := pairedComputer(t)
	if code, _ := call(t, srv, "POST", "/api/invites", deviceTok, map[string]any{"id": "inv-expired-000000001",
		"token_hash": store.HashToken("t"), "expires_at": time.Now().Add(-time.Minute).Unix()}); code != 400 {
		t.Fatalf("an already-expired invite was accepted: %d", code)
	}
}
