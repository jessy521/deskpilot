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
