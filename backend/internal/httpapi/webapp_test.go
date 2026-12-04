package httpapi

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/config"
	"github.com/jessy/deskpilot/backend/internal/hub"
	"github.com/jessy/deskpilot/backend/internal/pairing"
	"github.com/jessy/deskpilot/backend/internal/store"
)

func webServer(t *testing.T, webDir string) *httptest.Server {
	t.Helper()
	st, err := store.Open(filepath.Join(t.TempDir(), "t.db"))
	if err != nil {
		t.Fatal(err)
	}
	a := auth.New([]byte("0123456789abcdef0123456789abcdef"), time.Hour)
	a.UserExists = func(ctx context.Context, id string) bool { _, err := st.UserByID(ctx, id); return err == nil }
	cfg := config.Config{AllowSignup: true, AllowedOrigins: "*", WebDir: webDir, LiveKitURL: "wss://proj-abc.livekit.cloud"}
	srv := httptest.NewServer(New(cfg, a, st, hub.New(nil), pairing.New(st, time.Minute)).Routes())
	t.Cleanup(srv.Close)
	return srv
}

func get(t *testing.T, url string) (*http.Response, string) {
	t.Helper()
	res, err := http.Get(url)
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	b, _ := io.ReadAll(res.Body)
	return res, string(b)
}

func TestWebAppFilesFallbackAndHeaders(t *testing.T) {
	dir := t.TempDir()
	os.MkdirAll(filepath.Join(dir, "assets"), 0o755)
	os.WriteFile(filepath.Join(dir, "index.html"), []byte("<html>app</html>"), 0o644)
	os.WriteFile(filepath.Join(dir, "assets", "index-abc.js"), []byte("console.log(1)"), 0o644)
	os.WriteFile(filepath.Join(filepath.Dir(dir), "secret.txt"), []byte("nope"), 0o644)
	srv := webServer(t, dir)

	res, body := get(t, srv.URL+"/app/assets/index-abc.js")
	if res.StatusCode != 200 || body != "console.log(1)" || !strings.Contains(res.Header.Get("Cache-Control"), "immutable") {
		t.Fatalf("asset: %d %q %q", res.StatusCode, body, res.Header.Get("Cache-Control"))
	}
	for _, p := range []string{"/app/", "/app/pair", "/app/c/dev-1"} { // the app's own routes
		res, body = get(t, srv.URL+p)
		if res.StatusCode != 200 || body != "<html>app</html>" || res.Header.Get("Cache-Control") != "no-cache" {
			t.Fatalf("%s: %d %q", p, res.StatusCode, body)
		}
		csp := res.Header.Get("Content-Security-Policy")
		for _, want := range []string{"script-src 'self'", "frame-ancestors 'none'", "wss://*.livekit.cloud"} {
			if !strings.Contains(csp, want) {
				t.Fatalf("CSP lacks %q: %s", want, csp)
			}
		}
		if res.Header.Get("Referrer-Policy") != "no-referrer" {
			t.Fatal("no referrer policy")
		}
	}
	if res, _ := get(t, srv.URL+"/app/assets/missing.js"); res.StatusCode != 404 {
		t.Fatalf("missing asset should be 404, got %d", res.StatusCode)
	}
	if _, body := get(t, srv.URL+"/app/../secret.txt"); strings.Contains(body, "nope") {
		t.Fatal("served a file outside the web folder")
	}
	if _, body := get(t, srv.URL+"/app/%2e%2e/secret.txt"); strings.Contains(body, "nope") {
		t.Fatal("served a file outside the web folder (encoded)")
	}
}

func TestWebAppManifestAndPermissions(t *testing.T) {
	dir := t.TempDir()
	os.WriteFile(filepath.Join(dir, "index.html"), []byte("<html>app</html>"), 0o644)
	os.WriteFile(filepath.Join(dir, "manifest.webmanifest"), []byte(`{"name":"Lapwing"}`), 0o644)
	os.WriteFile(filepath.Join(dir, "sw.js"), []byte("self.x=1"), 0o644)
	srv := webServer(t, dir)
	res, _ := get(t, srv.URL+"/app/manifest.webmanifest")
	if ct := res.Header.Get("Content-Type"); !strings.HasPrefix(ct, "application/manifest+json") {
		t.Fatalf("manifest type %q", ct)
	}
	res, _ = get(t, srv.URL+"/app/sw.js")
	if res.Header.Get("Cache-Control") != "no-cache" || !strings.Contains(res.Header.Get("Content-Type"), "javascript") {
		t.Fatalf("service worker headers: %v", res.Header)
	}
	if pp := res.Header.Get("Permissions-Policy"); !strings.Contains(pp, "microphone=(self)") || !strings.Contains(pp, "camera=(self)") {
		t.Fatalf("permissions policy %q", pp)
	}
}

func TestWebAppOffWithoutAFolder(t *testing.T) {
	srv := webServer(t, "")
	if res, _ := get(t, srv.URL+"/app/"); res.StatusCode != 404 {
		t.Fatalf("want 404, got %d", res.StatusCode)
	}
}

func TestSocketsRefuseOtherWebsites(t *testing.T) {
	srv := webServer(t, "")
	tok := signUp(t, srv, "jess@example.com")
	claimToken, deviceToken := "claim", "device-token"
	_, out := call(t, srv, "POST", "/api/pairing/offer", "", map[string]string{
		"token_hash": store.HashToken(claimToken), "device_token_hash": store.HashToken(deviceToken), "name": "Mac", "os": "darwin"})
	_, out = call(t, srv, "POST", "/api/pairing/claim", tok, map[string]any{"offer_id": out["offer_id"], "token": claimToken,
		"phone": map[string]string{"pub": "cA==", "name": "Chrome", "mac": "bQ=="}})
	dev := out["device_id"].(string)
	wsURL := "ws" + strings.TrimPrefix(srv.URL, "http") + "/ws/phone?device_id=" + dev + "&token=" + tok

	dial := func(origin string) error {
		h := http.Header{}
		if origin != "" {
			h.Set("Origin", origin)
		}
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		c, _, err := websocket.Dial(ctx, wsURL, &websocket.DialOptions{HTTPHeader: h})
		if err == nil {
			c.CloseNow()
		}
		return err
	}
	if err := dial(""); err != nil { // the apps send no Origin
		t.Fatalf("no Origin refused: %v", err)
	}
	if err := dial(srv.URL); err != nil { // the web client, from this site
		t.Fatalf("own site refused: %v", err)
	}
	if err := dial("https://evil.example"); err == nil {
		t.Fatal("another website was let in")
	}
}
