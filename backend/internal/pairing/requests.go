package pairing

// Requests are the mailboxes for "pair a browser with the phone"
// (docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md).
//
// A signed-in browser opens one and shows its id in a QR with its public key and a secret. The phone
// scans it and, over its own encrypted channel, asks each of its computers to add the browser. Each
// computer then posts its answer here: its name, its public key and a MAC made with the secret. The
// browser long-polls for the answers and checks each MAC. Nothing here is secret: the backend can't make
// a valid MAC (it never sees the secret), so it can't slip in a key of its own.

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"sync"
	"time"
)

const (
	RequestTTL         = 10 * time.Minute
	MaxOpenPerUser     = 3
	MaxAnswersPerReq   = 20
	requestIDBytes     = 18
	answerKeyAndMacLen = 32
)

var (
	ErrNoRequest    = errors.New("that code has expired; make a new one")
	ErrTooMany      = errors.New("too many open codes; use one of them or wait a few minutes")
	ErrAnswered     = errors.New("this computer has already answered")
	ErrFull         = errors.New("this code has had enough answers")
	ErrBadAnswer    = errors.New("bad answer (key and proof must be 32 bytes each)")
	errWrongAccount = ErrNoRequest // another account's code looks the same as a missing one
)

// Answer is one computer's reply: who it is, its public key and its proof (base64url, 32 bytes each).
type Answer struct {
	DeviceID  string `json:"device_id"`
	Name      string `json:"name"`
	LaptopPub string `json:"laptop_pub"`
	MAC       string `json:"mac"`
}

type request struct {
	userID  string
	expires time.Time
	answers []Answer
	wake    chan struct{} // closed (and replaced) on every answer
}

// Requests holds the open mailboxes in memory: a restart only means making a new code.
type Requests struct {
	mu   sync.Mutex
	open map[string]*request
	now  func() time.Time
}

func NewRequests() *Requests {
	return &Requests{open: map[string]*request{}, now: time.Now}
}

func (rs *Requests) sweep() {
	now := rs.now()
	for id, r := range rs.open {
		if !now.Before(r.expires) {
			delete(rs.open, id)
			close(r.wake) // anyone waiting returns and sees it gone
		}
	}
}

// Create opens a mailbox for this user.
func (rs *Requests) Create(userID string) (string, time.Time, error) {
	rs.mu.Lock()
	defer rs.mu.Unlock()
	rs.sweep()
	n := 0
	for _, r := range rs.open {
		if r.userID == userID {
			n++
		}
	}
	if n >= MaxOpenPerUser {
		return "", time.Time{}, ErrTooMany
	}
	b := make([]byte, requestIDBytes)
	if _, err := rand.Read(b); err != nil {
		return "", time.Time{}, err
	}
	id := base64.RawURLEncoding.EncodeToString(b)
	r := &request{userID: userID, expires: rs.now().Add(RequestTTL), wake: make(chan struct{})}
	rs.open[id] = r
	return id, r.expires, nil
}

func validKey(s string) bool {
	b, err := base64.RawURLEncoding.DecodeString(s)
	return err == nil && len(b) == answerKeyAndMacLen
}

// Answer records a computer's reply. The computer must be on the account that opened the mailbox.
func (rs *Requests) Answer(id, deviceUserID string, a Answer) error {
	if !validKey(a.LaptopPub) || !validKey(a.MAC) || a.DeviceID == "" {
		return ErrBadAnswer
	}
	a.Name = clip(a.Name, 80)
	rs.mu.Lock()
	defer rs.mu.Unlock()
	rs.sweep()
	r := rs.open[id]
	if r == nil || r.userID != deviceUserID {
		return errWrongAccount
	}
	for _, old := range r.answers {
		if old.DeviceID == a.DeviceID {
			return ErrAnswered
		}
	}
	if len(r.answers) >= MaxAnswersPerReq {
		return ErrFull
	}
	r.answers = append(r.answers, a)
	close(r.wake)
	r.wake = make(chan struct{})
	return nil
}

// Wait returns the answers after the first `after`, waiting up to `wait` for a new one. expired is true
// once the mailbox is gone; the answers it had are still returned on that last call if it was open at the
// start of it.
func (rs *Requests) Wait(ctx context.Context, id, userID string, after int, wait time.Duration) (
	answers []Answer, expires time.Time, err error) {
	deadline := time.NewTimer(wait)
	defer deadline.Stop()
	for {
		rs.mu.Lock()
		rs.sweep()
		r := rs.open[id]
		if r == nil || r.userID != userID {
			rs.mu.Unlock()
			return nil, time.Time{}, ErrNoRequest
		}
		if after < 0 {
			after = 0
		}
		if after < len(r.answers) {
			out := append([]Answer(nil), r.answers[after:]...)
			rs.mu.Unlock()
			return out, r.expires, nil
		}
		wake, exp := r.wake, r.expires
		rs.mu.Unlock()
		until := time.Until(exp)
		select {
		case <-wake:
		case <-deadline.C:
			return []Answer{}, exp, nil
		case <-time.After(until):
		case <-ctx.Done():
			return []Answer{}, exp, ctx.Err()
		}
	}
}
