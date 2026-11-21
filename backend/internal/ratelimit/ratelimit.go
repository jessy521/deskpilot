// Package ratelimit counts recent failures in a sliding window (simple brute-force guard).
package ratelimit

import (
	"sync"
	"time"
)

type Failures struct {
	Max    int
	Window time.Duration

	mu    sync.Mutex
	times []time.Time
}

// Blocked reports whether Max failures happened within the last Window.
func (f *Failures) Blocked() bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	cutoff := time.Now().Add(-f.Window)
	kept := f.times[:0]
	for _, t := range f.times {
		if t.After(cutoff) {
			kept = append(kept, t)
		}
	}
	f.times = kept
	return len(f.times) >= f.Max
}

func (f *Failures) Fail() {
	f.mu.Lock()
	f.times = append(f.times, time.Now())
	f.mu.Unlock()
}

// Keyed keeps a separate failure window per key (e.g. per email and per IP address).
type Keyed struct {
	Max    int
	Window time.Duration

	mu   sync.Mutex
	keys map[string]*Failures
}

func (k *Keyed) get(key string) *Failures {
	k.mu.Lock()
	defer k.mu.Unlock()
	if k.keys == nil {
		k.keys = map[string]*Failures{}
	}
	if len(k.keys) > 10000 { // forget everything rather than grow without bound
		k.keys = map[string]*Failures{}
	}
	f, ok := k.keys[key]
	if !ok {
		f = &Failures{Max: k.Max, Window: k.Window}
		k.keys[key] = f
	}
	return f
}

func (k *Keyed) Blocked(key string) bool { return k.get(key).Blocked() }
func (k *Keyed) Fail(key string)         { k.get(key).Fail() }
