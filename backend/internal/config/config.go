package config

import (
	"log"
	"os"
	"time"
)

type Config struct {
	Addr           string
	DBPath         string
	AllowSignup    bool
	JWTSecret      []byte
	UserTokenTTL   time.Duration
	PairCodeTTL    time.Duration
	LiveKitURL     string
	LiveKitAPIKey  string
	LiveKitSecret  string
	AllowedOrigins string
	ContactEmail   string // shown on /privacy and /delete-account (Play Store requires a contact)
	WebDir         string // the browser client's build (web/dist), served at /app; empty: not served
}

func Load() Config {
	c := Config{
		Addr:           env("DP_ADDR", ":8080"),
		DBPath:         env("DP_DB_PATH", "deskpilot.db"),
		AllowSignup:    env("DP_ALLOW_SIGNUP", "true") == "true",
		JWTSecret:      []byte(os.Getenv("DP_JWT_SECRET")),
		UserTokenTTL:   30 * 24 * time.Hour, // phones stay signed in; deleting the account invalidates it
		PairCodeTTL:    10 * time.Minute,
		LiveKitURL:     os.Getenv("LIVEKIT_URL"),
		LiveKitAPIKey:  os.Getenv("LIVEKIT_API_KEY"),
		LiveKitSecret:  os.Getenv("LIVEKIT_API_SECRET"),
		AllowedOrigins: env("DP_ALLOWED_ORIGINS", "*"),
		ContactEmail:   os.Getenv("DP_CONTACT_EMAIL"),
		WebDir:         os.Getenv("DP_WEB_DIR"),
	}
	if len(c.JWTSecret) < 32 {
		log.Fatal("DP_JWT_SECRET must be >= 32 chars")
	}
	return c
}

func env(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}
