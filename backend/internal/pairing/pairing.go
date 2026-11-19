// Package pairing links a desktop to a user via a short-lived 6-digit code.
package pairing

import (
	"context"
	"errors"
	"sync"
	"time"

	"github.com/google/uuid"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/store"
)

var ErrInvalidCode = errors.New("invalid or expired code")
var ErrRateLimited = errors.New("too many attempts")

type Service struct {
	store *store.Store
	ttl   time.Duration

	mu       sync.Mutex
	failures []time.Time // global failure window, simple brute-force guard
}

func New(s *store.Store, ttl time.Duration) *Service { return &Service{store: s, ttl: ttl} }

func (p *Service) Start(ctx context.Context, userID string) (string, time.Time, error) {
	code := auth.RandomDigits(6)
	exp := time.Now().Add(p.ttl)
	return code, exp, p.store.CreatePairingCode(ctx, code, userID, exp)
}

func (p *Service) Complete(ctx context.Context, code, name, osName string) (store.Device, string, error) {
	if p.limited() {
		return store.Device{}, "", ErrInvalidCode
	}
	userID, err := p.store.ConsumePairingCode(ctx, code)
	if errors.Is(err, store.ErrNotFound) {
		p.fail()
		return store.Device{}, "", ErrInvalidCode
	} else if err != nil {
		return store.Device{}, "", err
	}
	if name == "" {
		name = "My laptop"
	}
	dev := store.Device{ID: uuid.NewString(), UserID: userID, Name: name, OS: osName}
	token := auth.RandomToken(32)
	if err := p.store.CreateDevice(ctx, dev, token); err != nil {
		return store.Device{}, "", err
	}
	return dev, token, nil
}

// limited allows at most 10 failed attempts per 10 minutes.
func (p *Service) limited() bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	cutoff := time.Now().Add(-10 * time.Minute)
	kept := p.failures[:0]
	for _, t := range p.failures {
		if t.After(cutoff) {
			kept = append(kept, t)
		}
	}
	p.failures = kept
	return len(p.failures) >= 10
}

func (p *Service) fail() {
	p.mu.Lock()
	p.failures = append(p.failures, time.Now())
	p.mu.Unlock()
}
