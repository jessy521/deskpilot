FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod go.sum* ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/deskpilot-server ./cmd/server

FROM gcr.io/distroless/static-debian12
COPY --from=build /out/deskpilot-server /deskpilot-server
ENV DP_DB_PATH=/data/deskpilot.db
VOLUME ["/data"]
EXPOSE 8080
ENTRYPOINT ["/deskpilot-server"]
