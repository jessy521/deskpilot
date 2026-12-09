package httpapi

import (
	"encoding/base64"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/jessy/deskpilot/backend/internal/store"
)

// addComputer puts a computer on the account behind userToken and returns its device token.
func addComputer(t *testing.T, srv *httptest.Server, userToken, name string) string {
	t.Helper()
	claim, devTok := "claim-"+name, "device-token-"+name
	code, out := call(t, srv, "POST", "/api/pairing/offer", "", map[string]string{
		"token_hash": store.HashToken(claim), "device_token_hash": store.HashToken(devTok), "name": name, "os": "darwin"})
	if code != 200 {
		t.Fatalf("offer: %d %v", code, out)
	}
	phone := map[string]string{"pub": "cGhvbmUta2V5", "name": "iPhone", "mac": "bWFj"}
	if code, out := call(t, srv, "POST", "/api/pairing/claim", userToken,
		map[string]any{"offer_id": out["offer_id"], "token": claim, "phone": phone}); code != 200 {
		t.Fatalf("claim: %d %v", code, out)
	}
	return devTok
}

func k32(b byte) string {
	k := make([]byte, 32)
	k[0] = b
	return base64.RawURLEncoding.EncodeToString(k)
}

func TestBrowserIntroMailbox(t *testing.T) {
	IntroWait = 50 * time.Millisecond
	defer func() { IntroWait = 25 * time.Second }()
	srv := newServer(t)
	jess := signUp(t, srv, "jess@example.com")
	other := signUp(t, srv, "other@example.com")
	mac := addComputer(t, srv, jess, "MacBook")
	stranger := addComputer(t, srv, other, "Strangers PC")

	code, out := call(t, srv, "POST", "/api/pairing/requests", jess, nil)
	if code != 200 || out["id"] == nil {
		t.Fatalf("create: %d %v", code, out)
	}
	id := out["id"].(string)
	if code, _ := call(t, srv, "POST", "/api/pairing/requests", "", nil); code != 401 {
		t.Fatalf("creating needs a signed-in user, got %d", code)
	}

	// nothing yet: the poll ends empty
	code, out = call(t, srv, "GET", "/api/pairing/requests/"+id, jess, nil)
	if code != 200 || len(out["answers"].([]any)) != 0 {
		t.Fatalf("empty poll: %d %v", code, out)
	}

	answer := map[string]string{"laptop_pub": k32(1), "mac": k32(2), "name": "MacBook"}
	if code, _ := call(t, srv, "POST", "/api/pairing/requests/"+id+"/answer", stranger, answer); code != 404 {
		t.Fatalf("another account's computer must not answer, got %d", code)
	}
	if code, _ := call(t, srv, "POST", "/api/pairing/requests/"+id+"/answer", "nope", answer); code != 401 {
		t.Fatalf("unknown device must be refused, got %d", code)
	}
	if code, out := call(t, srv, "POST", "/api/pairing/requests/"+id+"/answer", mac, answer); code != 200 {
		t.Fatalf("answer: %d %v", code, out)
	}
	if code, out := call(t, srv, "POST", "/api/pairing/requests/"+id+"/answer", mac, answer); code != 200 || out["already"] != true {
		t.Fatalf("second answer: %d %v", code, out)
	}

	if code, _ := call(t, srv, "GET", "/api/pairing/requests/"+id, other, nil); code != 404 {
		t.Fatalf("another user must not read it, got %d", code)
	}
	code, out = call(t, srv, "GET", "/api/pairing/requests/"+id+"?after=0", jess, nil)
	answers := out["answers"].([]any)
	if code != 200 || len(answers) != 1 {
		t.Fatalf("poll: %d %v", code, out)
	}
	a := answers[0].(map[string]any)
	if a["laptop_pub"] != k32(1) || a["mac"] != k32(2) || a["name"] != "MacBook" || a["device_id"] == "" {
		t.Fatalf("answer not relayed as-is: %v", a)
	}
	code, out = call(t, srv, "GET", "/api/pairing/requests/"+id+"?after=1", jess, nil)
	if code != 200 || len(out["answers"].([]any)) != 0 {
		t.Fatalf("after=1: %d %v", code, out)
	}
	if code, _ := call(t, srv, "GET", "/api/pairing/requests/nonexistent", jess, nil); code != 404 {
		t.Fatalf("unknown id, got %d", code)
	}
}
