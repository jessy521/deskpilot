package httpapi

import (
	"context"
	"crypto/subtle"
	"errors"
	"net/http"
	"regexp"
	"time"

	"github.com/coder/websocket"

	"github.com/jessy/deskpilot/backend/internal/livekit"
	"github.com/jessy/deskpilot/backend/internal/store"
)

// Invites: a computer lets one guest (no account) watch, and maybe control, its screen for a while. The
// computer makes the invite (its secret stays in the link's fragment); the server only checks the guest token's
// hash and the expiry, relays the guest's encrypted messages, and gives it a subscribe-only LiveKit token. The
// computer decides whether to let the guest in. See docs/superpowers/plans/2026-12-08-invites.md.

var inviteID = regexp.MustCompile(`^[A-Za-z0-9_-]{16,64}$`)

func (api *API) createInvite(w http.ResponseWriter, r *http.Request) {
	dev, ok := api.deviceFromRequest(w, r)
	if !ok {
		return
	}
	var req struct {
		ID        string `json:"id"`
		TokenHash string `json:"token_hash"`
		ExpiresAt int64  `json:"expires_at"` // unix seconds
	}
	if !decode(w, r, &req) {
		return
	}
	exp := time.Unix(req.ExpiresAt, 0)
	if !inviteID.MatchString(req.ID) || len(req.TokenHash) != 64 || !exp.After(time.Now()) ||
		time.Until(exp) > store.MaxInviteTTL {
		writeErr(w, http.StatusBadRequest, "bad invite (id, token hash, or expiry up to 4 hours)")
		return
	}
	if err := api.store.CreateInvite(r.Context(), store.Invite{ID: req.ID, DeviceID: dev.ID, TokenHash: req.TokenHash,
		ExpiresAt: exp}); err != nil {
		writeErr(w, http.StatusConflict, "invite id in use")
		return
	}
	writeJSON(w, 200, map[string]any{"id": req.ID, "expires_at": exp.Unix()})
}

func (api *API) deleteInvite(w http.ResponseWriter, r *http.Request) {
	dev, ok := api.deviceFromRequest(w, r)
	if !ok {
		return
	}
	id := r.PathValue("id")
	if err := api.store.DeleteInvite(r.Context(), id, dev.ID); err != nil && !errors.Is(err, store.ErrNotFound) {
		writeErr(w, 500, "db error")
		return
	}
	api.hub.CloseGuest(dev.ID, id) // gone now, not at the guest's next reconnect
	w.WriteHeader(http.StatusNoContent)
}

// guestInvite checks an invite id and guest token (query or JSON) and returns the invite.
func (api *API) guestInvite(w http.ResponseWriter, r *http.Request, id, token string) (store.Invite, bool) {
	ip := clientIP(r)
	if api.guestFails.Blocked("ip:" + ip) {
		writeErr(w, http.StatusTooManyRequests, "too many attempts, try again later")
		return store.Invite{}, false
	}
	in, err := api.store.GetInvite(r.Context(), id)
	if err != nil || subtle.ConstantTimeCompare([]byte(store.HashToken(token)), []byte(in.TokenHash)) != 1 {
		api.guestFails.Fail("ip:" + ip)
		writeErr(w, http.StatusNotFound, "this invite has ended or the link is incomplete")
		return store.Invite{}, false
	}
	return in, true
}

func (api *API) guestWS(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	in, ok := api.guestInvite(w, r, q.Get("invite"), q.Get("token"))
	if !ok {
		return
	}
	if api.hub.GuestBusy(in.DeviceID, in.ID) {
		writeErr(w, http.StatusConflict, "someone is already connected with this invite")
		return
	}
	ws, err := websocket.Accept(w, r, api.wsOpts())
	if err != nil {
		return
	}
	defer ws.CloseNow()
	api.store.MarkInviteUsed(r.Context(), in.ID)
	// the connection ends with the invite, whatever happens on the computer's side
	ctx, cancel := context.WithDeadline(r.Context(), in.ExpiresAt)
	defer cancel()
	api.hub.ServeGuest(ctx, ws, in.DeviceID, in.ID)
}

func (api *API) guestLiveKitToken(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Invite string `json:"invite"`
		Token  string `json:"token"`
	}
	if !decode(w, r, &req) {
		return
	}
	in, ok := api.guestInvite(w, r, req.Invite, req.Token)
	if !ok {
		return
	}
	if !api.lk.Enabled() {
		writeErr(w, 503, "livekit not configured")
		return
	}
	ttl := time.Until(in.ExpiresAt)
	tok, err := api.lk.Mint("guest-"+in.ID[:8], livekit.RoomFor(in.DeviceID), false, ttl)
	if err != nil {
		writeErr(w, 500, "token error")
		return
	}
	writeJSON(w, 200, map[string]string{"url": api.lk.URL, "token": tok, "room": livekit.RoomFor(in.DeviceID)})
}
