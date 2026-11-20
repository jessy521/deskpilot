.PHONY: backend-run backend-build backend-test desktop-install desktop-test desktop-run desktop-app mobile-run up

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
	cd desktop && .venv/bin/deskpilot run

# Menu bar app (runs the agent; macOS permissions are granted to DeskPilot). Installs to ~/Applications.
desktop-app:
	desktop/macos/build.sh

mobile-run:
	cd mobile && flutter run --dart-define=API_BASE=http://$$(ipconfig getifaddr en0):8080

up:
	docker compose -f infra/docker-compose.yml up --build backend
