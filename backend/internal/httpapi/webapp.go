package httpapi

import (
	"io/fs"
	"mime"
	"net/http"
	"net/url"
	"os"
	"path"
	"strings"
)

func init() {
	// the browser client's web app manifest (Go's table doesn't know the extension)
	_ = mime.AddExtensionType(".webmanifest", "application/manifest+json")
}

// webApp serves the browser client's build (cfg.WebDir) at /app/. Unknown paths get index.html (the app
// routes them itself). Every response carries a strict Content-Security-Policy: scripts only from this
// site, connections only to this site and LiveKit, no framing.
func (api *API) webApp() http.Handler {
	if api.cfg.WebDir == "" {
		return http.NotFoundHandler()
	}
	files := os.DirFS(api.cfg.WebDir)
	csp := webCSP(api.cfg.LiveKitURL)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("Content-Security-Policy", csp)
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()") // camera: pairing QR; mic: voice
		h.Set("Cross-Origin-Opener-Policy", "same-origin")

		name := strings.TrimPrefix(path.Clean("/"+strings.TrimPrefix(r.URL.Path, "/app/")), "/")
		if name != "" && fs.ValidPath(name) {
			if st, err := fs.Stat(files, name); err == nil && !st.IsDir() {
				if strings.HasPrefix(name, "assets/") { // content-hashed names: cache for good
					h.Set("Cache-Control", "public, max-age=31536000, immutable")
				} else {
					h.Set("Cache-Control", "no-cache")
				}
				http.ServeFileFS(w, r, files, name)
				return
			}
			if strings.HasPrefix(name, "assets/") || path.Ext(name) != "" {
				http.NotFound(w, r) // a missing file, not a page
				return
			}
		}
		h.Set("Cache-Control", "no-cache")
		http.ServeFileFS(w, r, files, "index.html")
	})
}

// webCSP: LiveKit's URL is added to connect-src (its signalling socket and region lookup); on LiveKit Cloud
// any of the project's regional hosts.
func webCSP(liveKitURL string) string {
	connect := []string{"'self'"}
	if u, err := url.Parse(liveKitURL); err == nil && u.Host != "" {
		host := u.Host
		if strings.HasSuffix(host, ".livekit.cloud") {
			host = "*.livekit.cloud"
		}
		connect = append(connect, "wss://"+host, "https://"+host)
	}
	return strings.Join([]string{
		"default-src 'self'",
		"script-src 'self'",
		"worker-src 'self' blob:",
		"connect-src " + strings.Join(connect, " "),
		"media-src 'self' blob:",
		"img-src 'self' data: blob:",
		"style-src 'self'",
		"font-src 'self'",
		"object-src 'none'",
		"frame-ancestors 'none'",
		"base-uri 'none'",
		"form-action 'none'",
	}, "; ")
}
