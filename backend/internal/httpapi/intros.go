package httpapi

// Pairing a browser with the phone: the browser's mailbox (see pairing/requests.go and
// docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md).

import (
	"errors"
	"net/http"
	"strconv"
	"time"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/pairing"
)

// IntroWait is how long the browser's poll waits for a computer's answer.
var IntroWait = 25 * time.Second

// POST /api/pairing/requests (signed-in browser): open a mailbox.
func (api *API) createIntro(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	if api.offers.Blocked("intro:"+uid) || api.offers.Blocked("intro-ip:"+clientIP(r)) {
		writeErr(w, http.StatusTooManyRequests, "too many codes, try again later")
		return
	}
	api.offers.Fail("intro:" + uid)
	api.offers.Fail("intro-ip:" + clientIP(r))
	id, exp, err := api.intros.Create(uid)
	if errors.Is(err, pairing.ErrTooMany) {
		writeErr(w, http.StatusTooManyRequests, err.Error())
		return
	} else if err != nil {
		writeErr(w, 500, "couldn't make a code")
		return
	}
	writeJSON(w, 200, map[string]any{"id": id, "expires_at": exp.Unix()})
}

// GET /api/pairing/requests/{id}?after=n (the browser that opened it): the answers after the first n.
func (api *API) waitIntro(w http.ResponseWriter, r *http.Request) {
	uid, _ := auth.UserID(r.Context())
	after, _ := strconv.Atoi(r.URL.Query().Get("after"))
	answers, exp, err := api.intros.Wait(r.Context(), r.PathValue("id"), uid, after, IntroWait)
	if errors.Is(err, pairing.ErrNoRequest) {
		writeErr(w, http.StatusNotFound, err.Error())
		return
	} else if err != nil {
		return // the browser went away
	}
	writeJSON(w, 200, map[string]any{"answers": answers, "expires_at": exp.Unix()})
}

// POST /api/pairing/requests/{id}/answer (a computer, device token): its name, key and proof.
func (api *API) answerIntro(w http.ResponseWriter, r *http.Request) {
	dev, ok := api.deviceFromRequest(w, r)
	if !ok {
		return
	}
	var req struct {
		LaptopPub string `json:"laptop_pub"`
		MAC       string `json:"mac"`
		Name      string `json:"name"`
	}
	if !decode(w, r, &req) {
		return
	}
	name := req.Name
	if name == "" {
		name = dev.Name
	}
	err := api.intros.Answer(r.PathValue("id"), dev.UserID,
		pairing.Answer{DeviceID: dev.ID, Name: name, LaptopPub: req.LaptopPub, MAC: req.MAC})
	switch {
	case errors.Is(err, pairing.ErrNoRequest):
		writeErr(w, http.StatusNotFound, err.Error())
	case errors.Is(err, pairing.ErrAnswered):
		writeJSON(w, 200, map[string]any{"ok": true, "already": true})
	case err != nil:
		writeErr(w, http.StatusBadRequest, err.Error())
	default:
		writeJSON(w, 200, map[string]any{"ok": true})
	}
}
