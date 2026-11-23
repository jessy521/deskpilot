package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/config"
	"github.com/jessy/deskpilot/backend/internal/hub"
	"github.com/jessy/deskpilot/backend/internal/pairing"
	"github.com/jessy/deskpilot/backend/internal/store"
)

func newServer(t *testing.T) *httptest.Server {
	t.Helper()
	st, err := store.Open(filepath.Join(t.TempDir(), "t.db"))
	if err != nil {
		t.Fatal(err)
	}
	a := auth.New([]byte("0123456789abcdef0123456789abcdef"), time.Hour)
	a.UserExists = func(ctx context.Context, id string) bool { _, err := st.UserByID(ctx, id); return err == nil }
	cfg := config.Config{AllowSignup: true, AllowedOrigins: "*"}
	srv := httptest.NewServer(New(cfg, a, st, hub.New(nil), pairing.New(st, time.Minute)).Routes())
	t.Cleanup(srv.Close)
	return srv
}

func call(t *testing.T, srv *httptest.Server, method, path, token string, body any) (int, map[string]any) {
	t.Helper()
	var buf bytes.Buffer
	if body != nil {
		_ = json.NewEncoder(&buf).Encode(body)
	}
	req, _ := http.NewRequest(method, srv.URL+path, &buf)
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	out := map[string]any{}
	_ = json.NewDecoder(res.Body).Decode(&out)
	return res.StatusCode, out
}

func signUp(t *testing.T, srv *httptest.Server, email string) string {
	code, out := call(t, srv, "POST", "/api/auth/register", "", map[string]string{"email": email, "password": "correct horse"})
	if code != 200 {
		t.Fatalf("register %s: %d %v", email, code, out)
	}
	return out["token"].(string)
}

func TestAccounts(t *testing.T) {
	srv := newServer(t)
	tok := signUp(t, srv, "Jess@Example.com")
	if code, _ := call(t, srv, "POST", "/api/auth/register", "", map[string]string{"email": "jess@example.com", "password": "another one"}); code != 409 {
		t.Fatalf("duplicate email should be 409, got %d", code)
	}
	if code, _ := call(t, srv, "POST", "/api/auth/register", "", map[string]string{"email": "x@y.z", "password": "short"}); code != 400 {
		t.Fatalf("short password should be 400, got %d", code)
	}
	if code, _ := call(t, srv, "POST", "/api/auth/login", "", map[string]string{"email": "jess@example.com", "password": "wrong"}); code != 401 {
		t.Fatalf("wrong password should be 401, got %d", code)
	}
	code, out := call(t, srv, "POST", "/api/auth/login", "", map[string]string{"email": " JESS@example.com ", "password": "correct horse"})
	if code != 200 || out["token"] == "" {
		t.Fatalf("login: %d %v", code, out)
	}
	if code, out := call(t, srv, "GET", "/api/account", tok, nil); code != 200 || out["email"] != "jess@example.com" {
		t.Fatalf("account: %d %v", code, out)
	}
	if code, _ := call(t, srv, "POST", "/api/account/delete", tok, map[string]string{"password": "nope"}); code != 401 {
		t.Fatalf("delete with wrong password should be 401, got %d", code)
	}
	if code, _ := call(t, srv, "POST", "/api/account/delete", tok, map[string]string{"password": "correct horse"}); code != 204 {
		t.Fatalf("delete: %d", code)
	}
	if code, _ := call(t, srv, "GET", "/api/account", tok, nil); code != 401 {
		t.Fatalf("token of a deleted account must stop working, got %d", code)
	}
}

func TestQRPairingFlowRenameAndOwnership(t *testing.T) {
	srv := newServer(t)
	jess := signUp(t, srv, "jess@example.com")
	other := signUp(t, srv, "other@example.com")

	claimToken, deviceToken := "claim-token-from-qr", "device-token-kept-on-laptop"
	code, out := call(t, srv, "POST", "/api/pairing/offer", "", map[string]string{
		"token_hash": store.HashToken(claimToken), "device_token_hash": store.HashToken(deviceToken),
		"name": "Jess's MacBook", "os": "darwin"})
	if code != 200 {
		t.Fatalf("offer: %d %v", code, out)
	}
	offer := out["offer_id"].(string)

	// nothing claimed yet: the laptop's poll times out as "open" (the test server's poll waits 25 s, so
	// claim first, then poll)
	phone := map[string]string{"pub": "cGhvbmUta2V5", "name": "iPhone", "mac": "bWFj"}
	if code, _ := call(t, srv, "POST", "/api/pairing/claim", jess, map[string]any{"offer_id": offer, "token": "wrong", "phone": phone}); code != 400 {
		t.Fatalf("wrong claim token should be 400, got %d", code)
	}
	code, out = call(t, srv, "POST", "/api/pairing/claim", jess, map[string]any{"offer_id": offer, "token": claimToken, "phone": phone})
	if code != 200 {
		t.Fatalf("claim: %d %v", code, out)
	}
	deviceID := out["device_id"].(string)
	if code, _ := call(t, srv, "POST", "/api/pairing/claim", other, map[string]any{"offer_id": offer, "token": claimToken, "phone": phone}); code != 400 {
		t.Fatalf("an offer can be claimed only once, got %d", code)
	}

	// only the laptop that made the offer (knows the device token) can read the claim, and only once
	if code, _ := call(t, srv, "GET", "/api/pairing/offer/"+offer, "someone-else", nil); code != 404 {
		t.Fatalf("poll with the wrong device token should be 404, got %d", code)
	}
	code, out = call(t, srv, "GET", "/api/pairing/offer/"+offer, deviceToken, nil)
	if code != 200 || out["status"] != "claimed" || out["device_id"] != deviceID {
		t.Fatalf("poll: %d %v", code, out)
	}
	if p := out["phone"].(map[string]any); p["pub"] != "cGhvbmUta2V5" || p["mac"] != "bWFj" {
		t.Fatalf("phone claim not relayed as-is: %v", p)
	}
	if code, _ := call(t, srv, "GET", "/api/pairing/offer/"+offer, deviceToken, nil); code != 404 {
		t.Fatalf("claim must be delivered once, got %d", code)
	}

	// the laptop is on jess's account only
	req, _ := http.NewRequest("GET", srv.URL+"/api/devices", nil)
	req.Header.Set("Authorization", "Bearer "+other)
	res, _ := http.DefaultClient.Do(req)
	var otherDevs []map[string]any
	_ = json.NewDecoder(res.Body).Decode(&otherDevs)
	res.Body.Close()
	if len(otherDevs) != 0 {
		t.Fatalf("another account must not see jess's laptop: %v", otherDevs)
	}

	// rename: owner only
	if code, _ := call(t, srv, "PATCH", "/api/devices/"+deviceID, other, map[string]string{"name": "mine now"}); code != 404 {
		t.Fatalf("rename by another account should be 404, got %d", code)
	}
	if code, out := call(t, srv, "PATCH", "/api/devices/"+deviceID, jess, map[string]string{"name": "Work Mac"}); code != 200 || out["name"] != "Work Mac" {
		t.Fatalf("rename: %d %v", code, out)
	}

	// adding a second phone to the paired laptop: the laptop authenticates with its device token, and
	// only the same account can claim it
	claim2 := "second-claim"
	code, out = call(t, srv, "POST", "/api/pairing/offer", deviceToken, map[string]string{"token_hash": store.HashToken(claim2)})
	if code != 200 {
		t.Fatalf("offer for second phone: %d %v", code, out)
	}
	offer2 := out["offer_id"].(string)
	if code, _ := call(t, srv, "POST", "/api/pairing/claim", other, map[string]any{"offer_id": offer2, "token": claim2, "phone": phone}); code != 400 {
		t.Fatalf("another account must not attach a phone to jess's laptop, got %d", code)
	}
	// (that attempt didn't consume the offer)
	if code, out := call(t, srv, "POST", "/api/pairing/claim", jess, map[string]any{"offer_id": offer2, "token": claim2, "phone": phone}); code != 200 || out["device_id"] != deviceID {
		t.Fatalf("second phone claim: %d %v", code, out)
	}
}

func TestPublicPages(t *testing.T) {
	srv := newServer(t)
	for path, want := range map[string]string{
		"/privacy":        "Lapwing privacy policy",
		"/delete-account": "Delete your Lapwing account",
	} {
		res, err := http.Get(srv.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		b, _ := io.ReadAll(res.Body)
		res.Body.Close()
		if res.StatusCode != 200 || !strings.Contains(string(b), want) {
			t.Fatalf("%s: %d, missing %q", path, res.StatusCode, want)
		}
		if ct := res.Header.Get("Content-Type"); !strings.HasPrefix(ct, "text/html") {
			t.Fatalf("%s: content type %q", path, ct)
		}
	}
}
