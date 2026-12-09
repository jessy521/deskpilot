package pairing

import (
	"context"
	"encoding/base64"
	"errors"
	"testing"
	"time"
)

func key(b byte) string {
	k := make([]byte, 32)
	k[0] = b
	return base64.RawURLEncoding.EncodeToString(k)
}

func answer(dev string) Answer {
	return Answer{DeviceID: dev, Name: "Mac " + dev, LaptopPub: key(1), MAC: key(2)}
}

func TestRequestLifecycle(t *testing.T) {
	rs := NewRequests()
	id, exp, err := rs.Create("u1")
	if err != nil || id == "" || time.Until(exp) < 9*time.Minute {
		t.Fatalf("create: %q %v %v", id, exp, err)
	}
	if err := rs.Answer(id, "u1", answer("d1")); err != nil {
		t.Fatal(err)
	}
	got, _, err := rs.Wait(context.Background(), id, "u1", 0, time.Second)
	if err != nil || len(got) != 1 || got[0].DeviceID != "d1" {
		t.Fatalf("wait: %+v %v", got, err)
	}
	// nothing new after the first: returns empty when the wait ends
	got, _, err = rs.Wait(context.Background(), id, "u1", 1, 20*time.Millisecond)
	if err != nil || len(got) != 0 {
		t.Fatalf("second wait: %+v %v", got, err)
	}
}

func TestWaitWakesOnAnswer(t *testing.T) {
	rs := NewRequests()
	id, _, _ := rs.Create("u1")
	go func() {
		time.Sleep(30 * time.Millisecond)
		_ = rs.Answer(id, "u1", answer("d1"))
	}()
	start := time.Now()
	got, _, err := rs.Wait(context.Background(), id, "u1", 0, 5*time.Second)
	if err != nil || len(got) != 1 {
		t.Fatalf("%+v %v", got, err)
	}
	if time.Since(start) > 2*time.Second {
		t.Fatal("the wait didn't end when the answer came")
	}
}

func TestOtherAccountsCantReadOrAnswer(t *testing.T) {
	rs := NewRequests()
	id, _, _ := rs.Create("u1")
	if err := rs.Answer(id, "u2", answer("d9")); !errors.Is(err, ErrNoRequest) {
		t.Fatalf("answer from another account: %v", err)
	}
	if _, _, err := rs.Wait(context.Background(), id, "u2", 0, time.Millisecond); !errors.Is(err, ErrNoRequest) {
		t.Fatalf("read by another account: %v", err)
	}
}

func TestOneAnswerPerComputerAndLimits(t *testing.T) {
	rs := NewRequests()
	id, _, _ := rs.Create("u1")
	if err := rs.Answer(id, "u1", answer("d1")); err != nil {
		t.Fatal(err)
	}
	if err := rs.Answer(id, "u1", answer("d1")); !errors.Is(err, ErrAnswered) {
		t.Fatalf("second answer: %v", err)
	}
	for i := 2; i <= MaxAnswersPerReq; i++ {
		if err := rs.Answer(id, "u1", answer(string(rune('a'+i)))); err != nil {
			t.Fatal(err)
		}
	}
	if err := rs.Answer(id, "u1", answer("zz")); !errors.Is(err, ErrFull) {
		t.Fatalf("too many answers: %v", err)
	}
	bad := answer("d2")
	bad.MAC = "short"
	if err := rs.Answer(id, "u1", bad); !errors.Is(err, ErrBadAnswer) {
		t.Fatalf("bad mac: %v", err)
	}
	for i := 1; i < MaxOpenPerUser; i++ {
		if _, _, err := rs.Create("u1"); err != nil {
			t.Fatal(err)
		}
	}
	if _, _, err := rs.Create("u1"); !errors.Is(err, ErrTooMany) {
		t.Fatalf("too many open: %v", err)
	}
	if _, _, err := rs.Create("u2"); err != nil {
		t.Fatalf("another user is not limited by u1: %v", err)
	}
}

func TestExpiry(t *testing.T) {
	rs := NewRequests()
	now := time.Now()
	rs.now = func() time.Time { return now }
	id, _, _ := rs.Create("u1")
	now = now.Add(RequestTTL + time.Second)
	if err := rs.Answer(id, "u1", answer("d1")); !errors.Is(err, ErrNoRequest) {
		t.Fatalf("answer after expiry: %v", err)
	}
	if _, _, err := rs.Wait(context.Background(), id, "u1", 0, time.Millisecond); !errors.Is(err, ErrNoRequest) {
		t.Fatalf("wait after expiry: %v", err)
	}
	for i := 0; i < MaxOpenPerUser; i++ { // expired ones don't count toward the limit
		if _, _, err := rs.Create("u1"); err != nil {
			t.Fatal(err)
		}
	}
}
