package ratelimit

import (
	"testing"
	"time"
)

func TestBlocksAfterMaxAndRecovers(t *testing.T) {
	f := &Failures{Max: 3, Window: 50 * time.Millisecond}
	for i := 0; i < 3; i++ {
		if f.Blocked() {
			t.Fatalf("blocked too early at %d", i)
		}
		f.Fail()
	}
	if !f.Blocked() {
		t.Fatal("expected blocked after 3 failures")
	}
	time.Sleep(60 * time.Millisecond)
	if f.Blocked() {
		t.Fatal("expected window to expire")
	}
}
