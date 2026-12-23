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
	intros  *pairing.Requests // browsers waiting for computers their phone added them to
	lk      livekit.Minter
	// brute-force guards: wrong passwords per email and per IP; pairing offers/claims per IP
	loginFails *ratelimit.Keyed
	pairFails  *ratelimit.Keyed
	offers     *ratelimit.Keyed
	guestFails *ratelimit.Keyed // wrong invite tokens per IP
}

func New(cfg config.Config, a *auth.Auth, s *store.Store, h *hub.Hub, p *pairing.Service) *API {
	return &API{cfg: cfg, auth: a, store: s, hub: h, pairing: p, intros: pairing.NewRequests(),
		lk:         livekit.Minter{URL: cfg.LiveKitURL, APIKey: cfg.LiveKitAPIKey, Secret: cfg.LiveKitSecret},
		loginFails: &ratelimit.Keyed{Max: 10, Window: 15 * time.Minute},
		pairFails:  &ratelimit.Keyed{Max: 10, Window: 10 * time.Minute},
		offers:     &ratelimit.Keyed{Max: 30, Window: 10 * time.Minute},
		guestFails: &ratelimit.Keyed{Max: 20, Window: 10 * time.Minute},
	}
}

func (api *API) Routes() http.Handler {
	mux := http.NewServeMux()
	user := api.auth.RequireUser

	// Browser client (web/): the page and its scripts, with a strict CSP
	mux.Handle("GET /app/", api.webApp())
	mux.Handle("GET /app", http.RedirectHandler("/app/", http.StatusMovedPermanently))

	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })

	// Public pages (Play Store: privacy policy URL, account deletion URL)
	mux.HandleFunc("GET /privacy", api.page("privacy.html"))
	mux.HandleFunc("GET /delete-account", api.page("delete-account.html"))

	// Accounts
	mux.HandleFunc("POST /api/auth/register", api.register)
	mux.HandleFunc("POST /api/auth/login", api.login)
	mux.Handle("GET /api/account", user(http.HandlerFunc(api.account)))
	mux.Handle("POST /api/account/delete", user(http.HandlerFunc(api.deleteAccount)))

	// Phone (user JWT)
	mux.Handle("POST /api/pairing/claim", user(http.HandlerFunc(api.pairClaim)))
	mux.Handle("POST /api/pairing/requests", user(http.HandlerFunc(api.createIntro)))
	mux.Handle("GET /api/pairing/requests/{id}", user(http.HandlerFunc(api.waitIntro)))
	mux.Handle("GET /api/devices", user(http.HandlerFunc(api.listDevices)))
	mux.Handle("PATCH /api/devices/{id}", user(http.HandlerFunc(api.renameDevice)))
	mux.Handle("DELETE /api/devices/{id}", user(http.HandlerFunc(api.revokeDevice)))
	mux.Handle("POST /api/livekit/token", user(http.HandlerFunc(api.phoneLiveKitToken)))
	mux.Handle("GET /ws/phone", user(http.HandlerFunc(api.phoneWS)))

	// Laptop (no account on the laptop: it is bound to the account of the phone that scans its QR)
	mux.HandleFunc("POST /api/pairing/offer", api.pairOffer)
	mux.HandleFunc("GET /api/pairing/offer/{id}", api.pairPoll)
	mux.HandleFunc("POST /api/pairing/requests/{id}/answer", api.answerIntro)
	mux.HandleFunc("POST /api/device/livekit/token", api.deviceLiveKitToken)
	mux.HandleFunc("GET /ws/device", api.deviceWS)
	mux.HandleFunc("POST /api/invites", api.createInvite)
	mux.HandleFunc("DELETE /api/invites/{id}", api.deleteInvite)

	// Guests (an invite link; no account): see invites.go
	mux.HandleFunc("GET /ws/guest", api.guestWS)
	mux.HandleFunc("POST /api/guest/livekit/token", api.guestLiveKitToken)

	return logging(cors(api.cfg.AllowedOrigins, mux))
}

// ---- accounts ----

type credentials struct {
	Email    string `json:"email"`
	Password string `json:"password"`
}

func clientIP(r *http.Request) string {
	if ip := r.Header.Get("X-Forwarded-For"); ip != "" { // set by Caddy in front of us
		return strings.TrimSpace(strings.Split(ip, ",")[0])
	}
	host, _, _ := strings.Cut(r.RemoteAddr, ":")
	return host
}

func (api *API) issue(w http.ResponseWriter, u store.User) {
	tok, exp, err := api.auth.IssueUserToken(u.ID)
	if err != nil {
		writeErr(w, 500, "token error")
		return
	}
	writeJSON(w, 200, map[string]any{"token": tok, "expires_at": exp, "user": map[string]string{"id": u.ID, "email": u.Email}})
}

func (api *API) register(w http.ResponseWriter, r *http.Request) {
	if !api.cfg.AllowSignup {
		writeErr(w, http.StatusForbidden, "sign-up is closed")
		return
	}
	var req credentials
	if !decode(w, r, &req) {
		return
	}
	email := store.NormalizeEmail(req.Email)
	if !strings.Contains(email, "@") || len(email) > 200 || !strings.Contains(email[strings.Index(email, "@"):], ".") {
		writeErr(w, http.StatusBadRequest, "enter a valid email address")
		return
	}
	if len(req.Password) < auth.MinPasswordLen || len(req.Password) > 200 {
		writeErr(w, http.StatusBadRequest, "use a password of at least 8 characters")
		return
	}
	if api.offers.Blocked("signup:" + clientIP(r)) {
		writeErr(w, http.StatusTooManyRequests, "too many sign-ups from here, try again later")
		return
	}
	api.offers.Fail("signup:" + clientIP(r)) // counts sign-ups per IP (not failures)
	hash, err := auth.HashPassword(req.Password)
	if err != nil {
		writeErr(w, 500, "error")
		return
	}
	u := store.User{ID: uuid.NewString(), Email: email}
	if err := api.store.CreateUser(r.Context(), u.ID, email, hash); errors.Is(err, store.ErrExists) {
		writeErr(w, http.StatusConflict, "an account with this email already exists — sign in instead")
		return
	} else if err != nil {
		writeErr(w, 500, "db error")
		return
	}
	api.issue(w, u)
}

func (api *API) login(w http.ResponseWriter, r *http.Request) {
	var req credentials
	if !decode(w, r, &req) {
		return
	}
	email, ip := store.NormalizeEmail(req.Email), clientIP(r)
	// Failed and blocked sign-ins are logged with where they came from (never the password), so the
	// owner of an account can tell their own mistakes from someone else guessing.
	logFail := func(outcome string) {
		slog.Warn("sign-in failed", "outcome", outcome, "email", email, "ip", ip, "user_agent", r.UserAgent())
	}
	if api.loginFails.Blocked("email:"+email) || api.loginFails.Blocked("ip:"+ip) {
		logFail("blocked")
		writeErr(w, http.StatusTooManyRequests, "too many failed sign-ins, try again in a few minutes")
		return
	}
	u, err := api.store.UserByEmail(r.Context(), email)
	if !auth.CheckPasswordOrDummy(u.PassHash(), req.Password) || err != nil {
		api.loginFails.Fail("email:" + email)
		api.loginFails.Fail("ip:" + ip)
		if err != nil {
			logFail("no such account")
		} else {
			logFail("wrong password")
		}
		writeErr(w, http.StatusUnauthorized, "wrong email or password")
		return
	}
	api.issue(w, u)
}

func (api *API) account(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	u, err := api.store.UserByID(r.Context(), uid)
	if err != nil {
		writeErr(w, 404, "not found")
		return
	}
	writeJSON(w, 200, map[string]any{"id": u.ID, "email": u.Email, "created_at": u.CreatedAt})
}

// deleteAccount needs the password again: it removes the account and unpairs every laptop.
func (api *API) deleteAccount(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Password string `json:"password"`
	}
	if !decode(w, r, &req) {
		return
	}
	uid, _ := auth.UserID(r.Context())
	u, err := api.store.UserByID(r.Context(), uid)
	if err != nil || !auth.CheckPassword(u.PassHash(), req.Password) {
		writeErr(w, http.StatusUnauthorized, "wrong password")
		return
	}
	if err := api.store.DeleteUser(r.Context(), uid); err != nil {
		writeErr(w, 500, "db error")
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- pairing (see package pairing for the protocol) ----

func (api *API) pairOffer(w http.ResponseWriter, r *http.Request) {
	ip := clientIP(r)
	if api.offers.Blocked("offer:" + ip) {
		writeErr(w, http.StatusTooManyRequests, "too many pairing attempts, try again later")
		return
	}
	api.offers.Fail("offer:" + ip)
	var req pairing.OfferRequest
	if !decode(w, r, &req) {
		return
	}
	var existing *store.Device // an already-paired laptop adding another phone authenticates itself
	if tok := auth.BearerToken(r); tok != "" {
		d, err := api.store.DeviceByToken(r.Context(), tok)
		if err != nil {
			writeErr(w, http.StatusUnauthorized, "unauthorized device")
			return
		}
		existing = &d
	}
	id, exp, err := api.pairing.Offer(r.Context(), req, existing)
	if err != nil {
		writeErr(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, 200, map[string]any{"offer_id": id, "expires_at": exp})
}

func (api *API) pairClaim(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	if api.pairFails.Blocked("user:"+uid) || api.pairFails.Blocked("ip:"+clientIP(r)) {
		writeErr(w, http.StatusTooManyRequests, "too many failed pairing attempts, try again later")
		return
	}
	var req struct {
		OfferID string        `json:"offer_id"`
		Token   string        `json:"token"`
		Phone   pairing.Claim `json:"phone"`
	}
	if !decode(w, r, &req) {
		return
	}
	dev, err := api.pairing.Claim(r.Context(), req.OfferID, req.Token, uid, req.Phone)
	switch {
	case errors.Is(err, pairing.ErrInvalid), errors.Is(err, pairing.ErrNotOwner):
		api.pairFails.Fail("user:" + uid)
		api.pairFails.Fail("ip:" + clientIP(r))
		writeErr(w, http.StatusBadRequest, err.Error())
	case err != nil:
		writeErr(w, 500, "pairing failed")
	default:
		writeJSON(w, 200, map[string]any{"device_id": dev.ID, "name": dev.Name, "os": dev.OS})
	}
}

// pairPoll: the laptop waits up to ~25 s for its QR to be scanned (long poll; it simply calls again).
func (api *API) pairPoll(w http.ResponseWriter, r *http.Request) {
	res, err := api.pairing.Poll(r.Context(), r.PathValue("id"), auth.BearerToken(r), 25*time.Second)
	if err != nil {
		writeErr(w, http.StatusNotFound, err.Error())
		return
	}
	writeJSON(w, 200, res)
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
		hub.Status
	}
	res := make([]out, 0, len(devs))
	for _, d := range devs {
		res = append(res, out{d, api.hub.Status(d.ID)})
	}
	writeJSON(w, 200, res)
}

func (api *API) renameDevice(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Name string `json:"name"`
	}
	if !decode(w, r, &req) {
		return
	}
	name := strings.TrimSpace(req.Name)
	if name == "" || len(name) > 60 {
		writeErr(w, http.StatusBadRequest, "name must be 1-60 characters")
		return
	}
	uid, _ := auth.UserID(r.Context())
	if err := api.store.RenameDevice(r.Context(), r.PathValue("id"), uid, name); err != nil {
		writeErr(w, 404, "not found")
		return
	}
	writeJSON(w, 200, map[string]string{"id": r.PathValue("id"), "name": name})
}

func (api *API) revokeDevice(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	if err := api.store.RevokeDevice(r.Context(), r.PathValue("id"), uid); err != nil {
		writeErr(w, 404, "not found")
		return
	}
	api.hub.Remove(r.PathValue("id")) // tell the laptop now, not whenever it next reconnects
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
		// The apps and the computer send no Origin and are let in; a browser always sends one, and it must
		// be this site (the web client) — another website can't open a socket with a token it got hold of.
		// (This is the library's default check: Origin absent, or its host equals the request's Host.)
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
