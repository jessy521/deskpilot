package livekit

import (
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

func grantOf(t *testing.T, tok, secret string) VideoGrant {
	t.Helper()
	c := &claims{}
	if _, err := jwt.ParseWithClaims(tok, c, func(*jwt.Token) (any, error) { return []byte(secret), nil }); err != nil {
		t.Fatal(err)
	}
	return c.Video
}

func TestPhoneCanSendDataButNotMedia(t *testing.T) {
	m := Minter{URL: "wss://x", APIKey: "k", Secret: "s3cret"}
	phone, _ := m.Mint("phone-1", RoomFor("d1"), false, time.Minute)
	g := grantOf(t, phone, "s3cret")
	if g.CanPublish || !g.CanSubscribe || !g.CanPublishData || g.Room != "device-d1" {
		t.Fatalf("phone grant wrong: %+v", g)
	}
	desk, _ := m.Mint("desktop-d1", RoomFor("d1"), true, time.Minute)
	g = grantOf(t, desk, "s3cret")
	if !g.CanPublish || g.CanSubscribe || !g.CanPublishData {
		t.Fatalf("desktop grant wrong: %+v", g)
	}
}
