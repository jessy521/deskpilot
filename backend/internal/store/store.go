// Package store persists users, devices and pairing codes in SQLite.
package store

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"time"

	_ "modernc.org/sqlite"
)

var ErrNotFound = errors.New("not found")

type Device struct {
	ID        string    `json:"id"`
	UserID    string    `json:"user_id"`
	Name      string    `json:"name"`
	OS        string    `json:"os"`
	CreatedAt time.Time `json:"created_at"`
	LastSeen  time.Time `json:"last_seen"`
}

type Store struct{ db *sql.DB }

const schema = `
CREATE TABLE IF NOT EXISTS devices (
  id          TEXT PRIMARY KEY,
  user_id     TEXT NOT NULL,
  name        TEXT NOT NULL,
  os          TEXT NOT NULL DEFAULT '',
  token_hash  TEXT NOT NULL UNIQUE,
  created_at  INTEGER NOT NULL,
  last_seen   INTEGER NOT NULL DEFAULT 0,
  revoked     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pairing_codes (
  code        TEXT PRIMARY KEY,
  user_id     TEXT NOT NULL,
  expires_at  INTEGER NOT NULL,
  used        INTEGER NOT NULL DEFAULT 0
);`

func Open(path string) (*Store, error) {
	db, err := sql.Open("sqlite", path+"?_pragma=journal_mode(WAL)&_pragma=busy_timeout(5000)")
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	if _, err := db.Exec(schema); err != nil {
		return nil, err
	}
	return &Store{db: db}, nil
}

func HashToken(t string) string {
	h := sha256.Sum256([]byte(t))
	return hex.EncodeToString(h[:])
}

func (s *Store) CreatePairingCode(ctx context.Context, code, userID string, exp time.Time) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO pairing_codes(code,user_id,expires_at) VALUES(?,?,?)`, code, userID, exp.Unix())
	return err
}

// ConsumePairingCode marks a code used and returns its user, atomically.
func (s *Store) ConsumePairingCode(ctx context.Context, code string) (string, error) {
	var userID string
	err := s.db.QueryRowContext(ctx,
		`UPDATE pairing_codes SET used=1 WHERE code=? AND used=0 AND expires_at>? RETURNING user_id`,
		code, time.Now().Unix()).Scan(&userID)
	if errors.Is(err, sql.ErrNoRows) {
		return "", ErrNotFound
	}
	return userID, err
}

func (s *Store) CreateDevice(ctx context.Context, d Device, token string) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO devices(id,user_id,name,os,token_hash,created_at) VALUES(?,?,?,?,?,?)`,
		d.ID, d.UserID, d.Name, d.OS, HashToken(token), time.Now().Unix())
	return err
}

func (s *Store) DeviceByToken(ctx context.Context, token string) (Device, error) {
	var d Device
	var created, seen int64
	err := s.db.QueryRowContext(ctx,
		`SELECT id,user_id,name,os,created_at,last_seen FROM devices WHERE token_hash=? AND revoked=0`,
		HashToken(token)).Scan(&d.ID, &d.UserID, &d.Name, &d.OS, &created, &seen)
	if errors.Is(err, sql.ErrNoRows) {
		return d, ErrNotFound
	}
	d.CreatedAt, d.LastSeen = time.Unix(created, 0), time.Unix(seen, 0)
	return d, err
}

func (s *Store) DeviceOwnedBy(ctx context.Context, id, userID string) (Device, error) {
	var d Device
	var created, seen int64
	err := s.db.QueryRowContext(ctx,
		`SELECT id,user_id,name,os,created_at,last_seen FROM devices WHERE id=? AND user_id=? AND revoked=0`,
		id, userID).Scan(&d.ID, &d.UserID, &d.Name, &d.OS, &created, &seen)
	if errors.Is(err, sql.ErrNoRows) {
		return d, ErrNotFound
	}
	d.CreatedAt, d.LastSeen = time.Unix(created, 0), time.Unix(seen, 0)
	return d, err
}

func (s *Store) ListDevices(ctx context.Context, userID string) ([]Device, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT id,user_id,name,os,created_at,last_seen FROM devices WHERE user_id=? AND revoked=0 ORDER BY created_at`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Device{}
	for rows.Next() {
		var d Device
		var created, seen int64
		if err := rows.Scan(&d.ID, &d.UserID, &d.Name, &d.OS, &created, &seen); err != nil {
			return nil, err
		}
		d.CreatedAt, d.LastSeen = time.Unix(created, 0), time.Unix(seen, 0)
		out = append(out, d)
	}
	return out, rows.Err()
}

func (s *Store) RevokeDevice(ctx context.Context, id, userID string) error {
	res, err := s.db.ExecContext(ctx, `UPDATE devices SET revoked=1 WHERE id=? AND user_id=?`, id, userID)
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrNotFound
	}
	return nil
}

func (s *Store) TouchDevice(ctx context.Context, id string) {
	_, _ = s.db.ExecContext(ctx, `UPDATE devices SET last_seen=? WHERE id=?`, time.Now().Unix(), id)
}
