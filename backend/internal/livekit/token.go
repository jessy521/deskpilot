// Package livekit mints LiveKit access tokens (HS256 JWT with a "video" grant).
// Kept dependency-free; swap for github.com/livekit/protocol/auth if you prefer.
package livekit

import (
	"time"

	"github.com/golang-jwt/jwt/v5"
)

type VideoGrant struct {
	Room           string `json:"room"`
	RoomJoin       bool   `json:"roomJoin"`
	CanPublish     bool   `json:"canPublish"`
	CanSubscribe   bool   `json:"canSubscribe"`
	CanPublishData bool   `json:"canPublishData"`
}

type claims struct {
	jwt.RegisteredClaims
	Name  string     `json:"name,omitempty"`
	Video VideoGrant `json:"video"`
}

type Minter struct {
	URL, APIKey, Secret string
}

func (m Minter) Enabled() bool { return m.APIKey != "" && m.Secret != "" && m.URL != "" }

// RoomFor returns the LiveKit room name for a device.
func RoomFor(deviceID string) string { return "device-" + deviceID }

// Mint returns a token. Desktops publish media; phones only subscribe to media.
// Both may send data messages: the phone sends take-over input, the desktop replies with state.
func (m Minter) Mint(identity, room string, publisher bool, ttl time.Duration) (string, error) {
	now := time.Now()
	c := claims{
		RegisteredClaims: jwt.RegisteredClaims{
			Issuer:    m.APIKey,
			Subject:   identity,
			NotBefore: jwt.NewNumericDate(now),
			ExpiresAt: jwt.NewNumericDate(now.Add(ttl)),
		},
		Name: identity,
		Video: VideoGrant{
			Room:           room,
			RoomJoin:       true,
			CanPublish:     publisher,
			CanSubscribe:   !publisher,
			CanPublishData: true,
		},
	}
	return jwt.NewWithClaims(jwt.SigningMethodHS256, c).SignedString([]byte(m.Secret))
}
