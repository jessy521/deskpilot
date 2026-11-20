// Package httpapi wires REST + WebSocket endpoints.
package httpapi

import (
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"
	"time"

	"github.com/coder/websocket"
	"github.com/google/uuid"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/config"
	"github.com/jessy/deskpilot/backend/internal/hub"
	"github.com/jessy/deskpilot/backend/internal/livekit"
	"github.com/jessy/deskpilot/backend/internal/pairing"
	"github.com/jessy/deskpilot/backend/internal/ratelimit"
	"github.com/jessy/deskpilot/backend/internal/store"
)

type API struct {
	cfg     config.Config
	auth    *auth.Auth
	store   *store.Store
	hub     *hub.Hub
	pairing *pairing.Service
	lk      livekit.Minter
	// global guard: the backend is public, so cap wrong-password attempts (owner waits at most 10 min)
	loginFails *ratelimit.Failures
}

func New(cfg config.Config, a *auth.Auth, s *store.Store, h *hub.Hub, p *pairing.Service) *API {
	return &API{cfg: cfg, auth: a, store: s, hub: h, pairing: p,
		lk:         livekit.Minter{URL: cfg.LiveKitURL, APIKey: cfg.LiveKitAPIKey, Secret: cfg.LiveKitSecret},
		loginFails: &ratelimit.Failures{Max: 20, Window: 10 * time.Minute}}
}

func (api *API) Routes() http.Handler {
	mux := http.NewServeMux()
	user := api.auth.RequireUser

	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })

	// Phone (user JWT)
	mux.HandleFunc("POST /api/auth/login", api.login)
	mux.Handle("POST /api/pairing/start", user(http.HandlerFunc(api.pairStart)))
	mux.Handle("GET /api/devices", user(http.HandlerFunc(api.listDevices)))
	mux.Handle("DELETE /api/devices/{id}", user(http.HandlerFunc(api.revokeDevice)))
	mux.Handle("POST /api/livekit/token", user(http.HandlerFunc(api.phoneLiveKitToken)))
	mux.Handle("GET /ws/phone", user(http.HandlerFunc(api.phoneWS)))

	// Desktop (device token)
	mux.HandleFunc("POST /api/pairing/complete", api.pairComplete)
	mux.HandleFunc("POST /api/device/livekit/token", api.deviceLiveKitToken)
	mux.HandleFunc("GET /ws/device", api.deviceWS)

	return logging(cors(api.cfg.AllowedOrigins, mux))
}

// ---- auth ----

func (api *API) login(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Password string `json:"password"`
	}
	if !decode(w, r, &req) {
		return
	}
	if api.loginFails.Blocked() {
		writeErr(w, http.StatusTooManyRequests, "too many failed logins, try again in a few minutes")
		return
	}
	if !api.auth.CheckPassword(req.Password) {
		api.loginFails.Fail()
		time.Sleep(500 * time.Millisecond) // slow brute force
		writeErr(w, http.StatusUnauthorized, "invalid credentials")
		return
	}
	tok, exp, err := api.auth.IssueUserToken(auth.AdminUserID)
	if err != nil {
		writeErr(w, 500, "token error")
		return
	}
	writeJSON(w, 200, map[string]any{"token": tok, "expires_at": exp})
}

// ---- pairing ----

func (api *API) pairStart(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	code, exp, err := api.pairing.Start(r.Context(), uid)
	if err != nil {
		writeErr(w, 500, "could not create code")
		return
	}
	writeJSON(w, 200, map[string]any{"code": code, "expires_at": exp})
}

func (api *API) pairComplete(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Code string `json:"code"`
		Name string `json:"name"`
		OS   string `json:"os"`
	}
	if !decode(w, r, &req) {
		return
	}
	dev, token, err := api.pairing.Complete(r.Context(), req.Code, req.Name, req.OS)
	if errors.Is(err, pairing.ErrInvalidCode) {
		writeErr(w, http.StatusBadRequest, "invalid or expired code")
		return
	} else if err != nil {
		writeErr(w, 500, "pairing failed")
		return
	}
	writeJSON(w, 200, map[string]any{"device_id": dev.ID, "device_token": token})
}

// ---- devices ----

func (api *API) listDevices(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	devs, err := api.store.ListDevices(r.Context(), uid)
	if err != nil {
		writeErr(w, 500, "db error")
		return
	}
	type out struct {
		store.Device
		Online bool `json:"online"`
	}
	res := make([]out, 0, len(devs))
	for _, d := range devs {
		res = append(res, out{d, api.hub.Online(d.ID)})
	}
	writeJSON(w, 200, res)
}

func (api *API) revokeDevice(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	if err := api.store.RevokeDevice(r.Context(), r.PathValue("id"), uid); err != nil {
		writeErr(w, 404, "not found")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- LiveKit ----

func (api *API) phoneLiveKitToken(w http.ResponseWriter, r *http.Request) {
	if !api.lk.Enabled() {
		writeErr(w, 503, "livekit not configured")
		return
	}
	var req struct {
		DeviceID string `json:"device_id"`
	}
	if !decode(w, r, &req) {
		return
	}
	uid, _ := auth.UserID(r.Context())
	if _, err := api.store.DeviceOwnedBy(r.Context(), req.DeviceID, uid); err != nil {
		writeErr(w, 404, "device not found")
		return
	}
	tok, err := api.lk.Mint("phone-"+uuid.NewString()[:8], livekit.RoomFor(req.DeviceID), false, time.Hour)
	if err != nil {
		writeErr(w, 500, "token error")
		return
	}
	writeJSON(w, 200, map[string]string{"url": api.lk.URL, "token": tok, "room": livekit.RoomFor(req.DeviceID)})
}

func (api *API) deviceLiveKitToken(w http.ResponseWriter, r *http.Request) {
	dev, ok := api.deviceFromRequest(w, r)
	if !ok {
		return
	}
	if !api.lk.Enabled() {
		writeErr(w, 503, "livekit not configured")
		return
	}
	tok, err := api.lk.Mint("desktop-"+dev.ID, livekit.RoomFor(dev.ID), true, 6*time.Hour)
	if err != nil {
		writeErr(w, 500, "token error")
		return
	}
	writeJSON(w, 200, map[string]string{"url": api.lk.URL, "token": tok, "room": livekit.RoomFor(dev.ID)})
}

// ---- WebSockets ----

func (api *API) phoneWS(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	deviceID := r.URL.Query().Get("device_id")
	if _, err := api.store.DeviceOwnedBy(r.Context(), deviceID, uid); err != nil {
		writeErr(w, 404, "device not found")
		return
	}
	ws, err := websocket.Accept(w, r, api.wsOpts())
	if err != nil {
		return
	}
	defer ws.CloseNow()
	api.hub.Serve(r.Context(), ws, deviceID, hub.Phone)
}

func (api *API) deviceWS(w http.ResponseWriter, r *http.Request) {
	dev, ok := api.deviceFromRequest(w, r)
	if !ok {
		return
	}
	ws, err := websocket.Accept(w, r, api.wsOpts())
	if err != nil {
		return
	}
	defer ws.CloseNow()
	ws.SetReadLimit(1 << 20)
	api.store.TouchDevice(r.Context(), dev.ID)
	api.hub.Serve(r.Context(), ws, dev.ID, hub.Desktop)
}

func (api *API) deviceFromRequest(w http.ResponseWriter, r *http.Request) (store.Device, bool) {
	dev, err := api.store.DeviceByToken(r.Context(), auth.BearerToken(r))
	if err != nil {
		writeErr(w, http.StatusUnauthorized, "unauthorized device")
		return dev, false
	}
	return dev, true
}

func (api *API) wsOpts() *websocket.AcceptOptions {
	opts := &websocket.AcceptOptions{}
	if api.cfg.AllowedOrigins == "*" {
		opts.InsecureSkipVerify = true // mobile apps send no Origin; tighten for web clients
	} else {
		opts.OriginPatterns = strings.Split(api.cfg.AllowedOrigins, ",")
	}
	return opts
}

// ---- helpers ----

func decode(w http.ResponseWriter, r *http.Request, v any) bool {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	if err := json.NewDecoder(r.Body).Decode(v); err != nil {
		writeErr(w, http.StatusBadRequest, "invalid json")
		return false
	}
	return true
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeErr(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func cors(origins string, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", origins)
		w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func logging(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		next.ServeHTTP(w, r)
		slog.Info("http", "method", r.Method, "path", r.URL.Path, "dur", time.Since(start))
	})
}
