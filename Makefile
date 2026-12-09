.PHONY: web-dev web-build web-test backend-run backend-build backend-test desktop-install desktop-test desktop-run desktop-app mobile-run up

-include .env
export

backend-run:
	cd backend && go mod tidy && go run ./cmd/server

backend-build:
	cd backend && go mod tidy && CGO_ENABLED=0 go build -o ../bin/deskpilot-server ./cmd/server

backend-test:
	cd backend && go vet ./... && go test ./...

desktop-install:
	cd desktop && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"

desktop-test:
	cd desktop && .venv/bin/pytest -q

desktop-run:
	cd desktop && .venv/bin/lapwing run

# Menu bar app (runs the agent; macOS permissions are granted to Lapwing). Installs to ~/Applications.
desktop-app:
	desktop/macos/build.sh

mobile-run:
	cd mobile && flutter run --dart-define=API_BASE=http://$$(ipconfig getifaddr en0):8080

up:
	docker compose -f infra/docker-compose.yml up --build backend

# Browser client (served by the backend at /app; set DP_WEB_DIR=web/dist)
web-dev:
	cd web && npm run dev

web-build:
	cd web && npm ci && npm run build

web-test:
	cd web && npm test
