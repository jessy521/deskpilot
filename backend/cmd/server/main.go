package main

import (
	"context"
	"errors"
	"log"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/jessy/deskpilot/backend/internal/auth"
	"github.com/jessy/deskpilot/backend/internal/config"
	"github.com/jessy/deskpilot/backend/internal/httpapi"
	"github.com/jessy/deskpilot/backend/internal/hub"
	"github.com/jessy/deskpilot/backend/internal/pairing"
	"github.com/jessy/deskpilot/backend/internal/store"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stdout, nil)))
	cfg := config.Load()

	st, err := store.Open(cfg.DBPath)
	if err != nil {
		log.Fatalf("open db: %v", err)
	}

	h := hub.New(func(id string) { st.TouchDevice(context.Background(), id) })
	a := auth.New(cfg.JWTSecret, cfg.UserTokenTTL)
	a.UserExists = func(ctx context.Context, id string) bool { _, err := st.UserByID(ctx, id); return err == nil }
	api := httpapi.New(cfg, a, st, h, pairing.New(st, cfg.PairCodeTTL))

	srv := &http.Server{Addr: cfg.Addr, Handler: api.Routes(), ReadHeaderTimeout: 10 * time.Second}

	go func() {
		slog.Info("deskpilot backend listening", "addr", cfg.Addr)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatal(err)
		}
	}()

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM)
	<-stop
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	_ = srv.Shutdown(ctx)
}
