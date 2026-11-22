// Package pairing links a laptop to a user's phone through a QR code, with end-to-end encryption
// built in from the first message.
//
//  1. The laptop creates an offer, sending only hashes: of the QR's claim token and of the device
//     token it will use afterwards. The QR also holds a pairing secret and the laptop's public key,
//     neither of which ever reaches the backend.
//  2. The signed-in phone scans the QR and claims the offer with the claim token, its own public key
//     and a MAC over both public keys made with the pairing secret.
//  3. The laptop long-polls its offer, receives the phone's public key and MAC, and verifies the MAC.
//     The backend can't forge it (it never saw the secret), so it can't slip in its own key.
//
// The backend's job is only: check the claim token, bind the laptop to the user, relay the claim.
package pairing

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"

	"github.com/jessy/deskpilot/backend/internal/store"
)

var (
	ErrInvalid  = errors.New("invalid or expired pairing code")
	ErrNotOwner = errors.New("that laptop belongs to another account")
)

type Service struct {
	store *store.Store
	ttl   time.Duration
}

func New(s *store.Store, ttl time.Duration) *Service { return &Service{store: s, ttl: ttl} }

type OfferRequest struct {
	TokenHash       string `json:"token_hash"`        // sha256 hex of the QR claim token
	DeviceTokenHash string `json:"device_token_hash"` // sha256 hex of the laptop's future device token
	Name            string `json:"name"`
	OS              string `json:"os"`
}

// Offer starts pairing. `existing` is set when an already-paired laptop is adding another phone.
func (p *Service) Offer(ctx context.Context, req OfferRequest, existing *store.Device) (string, time.Time, error) {
	if len(req.TokenHash) != 64 || (existing == nil && len(req.DeviceTokenHash) != 64) {
		return "", time.Time{}, ErrInvalid
	}
	o := store.Offer{
		ID: uuid.NewString(), TokenHash: strings.ToLower(req.TokenHash), DeviceTokenHash: strings.ToLower(req.DeviceTokenHash),
		Name: clip(req.Name, 60), OS: clip(req.OS, 20), ExpiresAt: time.Now().Add(p.ttl),
	}
	if o.Name == "" {
		o.Name = "My laptop"
	}
	if existing != nil {
		o.DeviceID, o.DeviceTokenHash, o.Name, o.OS = existing.ID, "", existing.Name, existing.OS
	}
	return o.ID, o.ExpiresAt, p.store.CreateOffer(ctx, o)
}

type Claim struct {
	Pub  string `json:"pub"`  // phone's X25519 public key (base64)
	Name string `json:"name"` // phone's display name
	MAC  string `json:"mac"`  // HMAC(pairing secret, transcript) (base64)
}

// Claim is called by a signed-in phone after scanning. A new laptop is created on the user's account.
func (p *Service) Claim(ctx context.Context, offerID, token, userID string, c Claim) (store.Device, error) {
	o, err := p.store.GetOffer(ctx, offerID)
	if err != nil || o.Status != "open" || store.HashToken(token) != o.TokenHash {
		return store.Device{}, ErrInvalid
	}
	if len(c.Pub) == 0 || len(c.Pub) > 100 || len(c.MAC) == 0 || len(c.MAC) > 100 {
		return store.Device{}, ErrInvalid
	}
	c.Name = clip(c.Name, 60)
	var dev store.Device
	if o.DeviceID != "" { // adding a phone to a laptop already on an account: must be the same account
		dev, err = p.store.DeviceOwnedBy(ctx, o.DeviceID, userID)
		if err != nil {
			return store.Device{}, ErrNotOwner
		}
	} else {
		dev = store.Device{ID: uuid.NewString(), UserID: userID, Name: o.Name, OS: o.OS}
	}
	claim, _ := json.Marshal(c)
	if err := p.store.ClaimOffer(ctx, o.ID, userID, dev.ID, string(claim)); err != nil {
		return store.Device{}, ErrInvalid // claimed by someone else a moment ago
	}
	if o.DeviceID == "" {
		if err := p.store.CreateDevice(ctx, dev, o.DeviceTokenHash); err != nil {
			return store.Device{}, err
		}
	}
	return dev, nil
}

type PollResult struct {
	Status   string `json:"status"` // open | claimed
	DeviceID string `json:"device_id,omitempty"`
	Phone    *Claim `json:"phone,omitempty"`
}

// Poll lets the laptop wait (up to `wait`) for its offer to be claimed. `deviceToken` proves it is the
// laptop that created the offer: it must match the device token hash it sent (or the paired laptop).
func (p *Service) Poll(ctx context.Context, offerID, deviceToken string, wait time.Duration) (PollResult, error) {
	deadline := time.Now().Add(wait)
	for {
		o, err := p.store.GetOffer(ctx, offerID)
		if err != nil {
			return PollResult{}, ErrInvalid
		}
		if !p.ownsOffer(ctx, o, deviceToken) {
			return PollResult{}, ErrInvalid
		}
		if o.Status == "claimed" {
			var c Claim
			_ = json.Unmarshal([]byte(o.Claim), &c)
			p.store.DeleteOffer(ctx, o.ID) // delivered once
			return PollResult{Status: "claimed", DeviceID: o.DeviceID, Phone: &c}, nil
		}
		if time.Now().After(deadline) {
			return PollResult{Status: "open"}, nil
		}
		select {
		case <-ctx.Done():
			return PollResult{Status: "open"}, nil
		case <-time.After(700 * time.Millisecond):
		}
	}
}

func (p *Service) ownsOffer(ctx context.Context, o store.Offer, deviceToken string) bool {
	if deviceToken == "" {
		return false
	}
	if o.DeviceTokenHash != "" {
		return store.HashToken(deviceToken) == o.DeviceTokenHash
	}
	d, err := p.store.DeviceByToken(ctx, deviceToken)
	return err == nil && d.ID == o.DeviceID
}

func clip(s string, n int) string {
	s = strings.TrimSpace(s)
	if len(s) > n {
		return s[:n]
	}
	return s
}
