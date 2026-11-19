// Package auth issues and verifies user JWTs and generates random secrets.
package auth

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"math/big"
	"net/http"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

// AdminUserID is the single user in "personal tool" mode.
const AdminUserID = "admin"

type ctxKey struct{}

type Auth struct {
	secret   []byte
	password string
	ttl      time.Duration
}

func New(secret []byte, password string, ttl time.Duration) *Auth {
	return &Auth{secret: secret, password: password, ttl: ttl}
}

func (a *Auth) CheckPassword(p string) bool {
	return subtle.ConstantTimeCompare([]byte(p), []byte(a.password)) == 1
}

func (a *Auth) IssueUserToken(userID string) (string, time.Time, error) {
	exp := time.Now().Add(a.ttl)
	t := jwt.NewWithClaims(jwt.SigningMethodHS256, jwt.RegisteredClaims{
		Subject:   userID,
		ExpiresAt: jwt.NewNumericDate(exp),
		IssuedAt:  jwt.NewNumericDate(time.Now()),
		Audience:  jwt.ClaimStrings{"deskpilot-user"},
	})
	s, err := t.SignedString(a.secret)
	return s, exp, err
}

func (a *Auth) VerifyUserToken(tok string) (string, error) {
	claims := &jwt.RegisteredClaims{}
	_, err := jwt.ParseWithClaims(tok, claims, func(t *jwt.Token) (any, error) {
		if t.Method != jwt.SigningMethodHS256 {
			return nil, fmt.Errorf("unexpected alg %v", t.Header["alg"])
		}
		return a.secret, nil
	}, jwt.WithAudience("deskpilot-user"))
	if err != nil {
		return "", err
	}
	return claims.Subject, nil
}

// RequireUser is middleware that accepts "Authorization: Bearer <jwt>"
// or, for WebSocket upgrades from mobile, "?token=<jwt>".
func (a *Auth) RequireUser(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		tok := BearerToken(r)
		uid, err := a.VerifyUserToken(tok)
		if err != nil {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), ctxKey{}, uid)))
	})
}

func UserID(ctx context.Context) (string, error) {
	uid, ok := ctx.Value(ctxKey{}).(string)
	if !ok {
		return "", errors.New("no user in context")
	}
	return uid, nil
}

func BearerToken(r *http.Request) string {
	if h := r.Header.Get("Authorization"); strings.HasPrefix(h, "Bearer ") {
		return strings.TrimPrefix(h, "Bearer ")
	}
	return r.URL.Query().Get("token")
}

// RandomToken returns a URL-safe random token with n bytes of entropy.
func RandomToken(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return base64.RawURLEncoding.EncodeToString(b)
}

// RandomDigits returns an n-digit numeric code.
func RandomDigits(n int) string {
	var sb strings.Builder
	for i := 0; i < n; i++ {
		d, _ := rand.Int(rand.Reader, big.NewInt(10))
		sb.WriteString(d.String())
	}
	return sb.String()
}
