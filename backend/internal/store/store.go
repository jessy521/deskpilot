// Package store persists users, devices (laptops) and pairing offers in SQLite.
package store

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

var (
	ErrNotFound = errors.New("not found")
	ErrExists   = errors.New("already exists")
)

type User struct {
	ID        string    `json:"id"`
	Email     string    `json:"email"`
	CreatedAt time.Time `json:"created_at"`
	passHash  string
}

func (u User) PassHash() string { return u.passHash }

type Device struct {
	ID        string    `json:"id"`
	UserID    string    `json:"user_id"`
	Name      string    `json:"name"`
	OS        string    `json:"os"`
	CreatedAt time.Time `json:"created_at"`
	LastSeen  time.Time `json:"last_seen"`
}

// Offer is a laptop waiting to be paired from a phone (shown as a QR code). The backend only ever
// holds hashes of the laptop's secrets; the phone's claim (public key + MAC) is relayed as-is.
type Offer struct {
	ID              string
	TokenHash       string // hash of the claim token in the QR
	DeviceTokenHash string // the laptop's future device token (new laptop), or "" when adding a phone
	DeviceID        string // set when an already-paired laptop adds another phone
	Name, OS        string
	ExpiresAt       time.Time
	Status          string // open | claimed
	UserID          string
	Claim           string // JSON from the phone: {pub, name, mac}
}

type Store struct{ db *sql.DB }

const schema = `
CREATE TABLE IF NOT EXISTS users (
  id          TEXT PRIMARY KEY,
  email       TEXT NOT NULL UNIQUE,
  pass_hash   TEXT NOT NULL,
  created_at  INTEGER NOT NULL
);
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
CREATE INDEX IF NOT EXISTS devices_user ON devices(user_id);
CREATE TABLE IF NOT EXISTS pair_offers (
  id                 TEXT PRIMARY KEY,
  token_hash         TEXT NOT NULL,
  device_token_hash  TEXT NOT NULL DEFAULT '',
  device_id          TEXT NOT NULL DEFAULT '',
  name               TEXT NOT NULL DEFAULT '',
  os                 TEXT NOT NULL DEFAULT '',
  expires_at         INTEGER NOT NULL,
  status             TEXT NOT NULL DEFAULT 'open',
  user_id            TEXT NOT NULL DEFAULT '',
  claim              TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS invites (
  id          TEXT PRIMARY KEY,
  device_id   TEXT NOT NULL,
  token_hash  TEXT NOT NULL,
  expires_at  INTEGER NOT NULL,
  used_at     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS invites_device ON invites(device_id);
DROP TABLE IF EXISTS pairing_codes;`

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

// ---- users ----

func NormalizeEmail(e string) string { return strings.ToLower(strings.TrimSpace(e)) }

func (s *Store) CreateUser(ctx context.Context, id, email, passHash string) error {
	_, err := s.db.ExecContext(ctx, `INSERT INTO users(id,email,pass_hash,created_at) VALUES(?,?,?,?)`,
		id, NormalizeEmail(email), passHash, time.Now().Unix())
	if err != nil && strings.Contains(err.Error(), "UNIQUE") {
		return ErrExists
	}
	return err
}

func (s *Store) scanUser(row *sql.Row) (User, error) {
	var u User
	var created int64
	err := row.Scan(&u.ID, &u.Email, &u.passHash, &created)
	if errors.Is(err, sql.ErrNoRows) {
		return u, ErrNotFound
	}
	u.CreatedAt = time.Unix(created, 0)
	return u, err
}

func (s *Store) UserByEmail(ctx context.Context, email string) (User, error) {
	return s.scanUser(s.db.QueryRowContext(ctx,
		`SELECT id,email,pass_hash,created_at FROM users WHERE email=?`, NormalizeEmail(email)))
}

func (s *Store) UserByID(ctx context.Context, id string) (User, error) {
	return s.scanUser(s.db.QueryRowContext(ctx, `SELECT id,email,pass_hash,created_at FROM users WHERE id=?`, id))
}

// DeleteUser removes the account and revokes all its laptops (their tokens stop working at once).
func (s *Store) DeleteUser(ctx context.Context, id string) error {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if _, err := tx.ExecContext(ctx, `UPDATE devices SET revoked=1 WHERE user_id=?`, id); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `DELETE FROM pair_offers WHERE user_id=?`, id); err != nil {
		return err
	}
	if _, err := tx.ExecContext(ctx, `DELETE FROM users WHERE id=?`, id); err != nil {
		return err
	}
	return tx.Commit()
}

// ---- devices ----

const deviceCols = `id,user_id,name,os,created_at,last_seen`

func scanDevice(sc interface{ Scan(...any) error }) (Device, error) {
	var d Device
	var created, seen int64
	err := sc.Scan(&d.ID, &d.UserID, &d.Name, &d.OS, &created, &seen)
	if errors.Is(err, sql.ErrNoRows) {
		return d, ErrNotFound
	}
	d.CreatedAt, d.LastSeen = time.Unix(created, 0), time.Unix(seen, 0)
	return d, err
}

func (s *Store) CreateDevice(ctx context.Context, d Device, tokenHash string) error {
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO devices(id,user_id,name,os,token_hash,created_at) VALUES(?,?,?,?,?,?)`,
		d.ID, d.UserID, d.Name, d.OS, tokenHash, time.Now().Unix())
	return err
}

func (s *Store) DeviceByToken(ctx context.Context, token string) (Device, error) {
	return scanDevice(s.db.QueryRowContext(ctx,
		`SELECT `+deviceCols+` FROM devices WHERE token_hash=? AND revoked=0`, HashToken(token)))
}

func (s *Store) DeviceOwnedBy(ctx context.Context, id, userID string) (Device, error) {
	return scanDevice(s.db.QueryRowContext(ctx,
		`SELECT `+deviceCols+` FROM devices WHERE id=? AND user_id=? AND revoked=0`, id, userID))
}

func (s *Store) ListDevices(ctx context.Context, userID string) ([]Device, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT `+deviceCols+` FROM devices WHERE user_id=? AND revoked=0 ORDER BY created_at`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Device{}
	for rows.Next() {
		d, err := scanDevice(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, d)
	}
	return out, rows.Err()
}

func (s *Store) RenameDevice(ctx context.Context, id, userID, name string) error {
	res, err := s.db.ExecContext(ctx, `UPDATE devices SET name=? WHERE id=? AND user_id=? AND revoked=0`,
		name, id, userID)
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrNotFound
	}
	return nil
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

// ---- pairing offers ----

func (s *Store) CreateOffer(ctx context.Context, o Offer) error {
	_, _ = s.db.ExecContext(ctx, `DELETE FROM pair_offers WHERE expires_at<?`, time.Now().Unix()) // housekeeping
	_, err := s.db.ExecContext(ctx,
		`INSERT INTO pair_offers(id,token_hash,device_token_hash,device_id,name,os,expires_at) VALUES(?,?,?,?,?,?,?)`,
		o.ID, o.TokenHash, o.DeviceTokenHash, o.DeviceID, o.Name, o.OS, o.ExpiresAt.Unix())
	return err
}

func (s *Store) GetOffer(ctx context.Context, id string) (Offer, error) {
	var o Offer
	var exp int64
	err := s.db.QueryRowContext(ctx,
		`SELECT id,token_hash,device_token_hash,device_id,name,os,expires_at,status,user_id,claim
		 FROM pair_offers WHERE id=? AND expires_at>?`, id, time.Now().Unix()).
		Scan(&o.ID, &o.TokenHash, &o.DeviceTokenHash, &o.DeviceID, &o.Name, &o.OS, &exp, &o.Status, &o.UserID, &o.Claim)
	if errors.Is(err, sql.ErrNoRows) {
		return o, ErrNotFound
	}
	o.ExpiresAt = time.Unix(exp, 0)
	return o, err
}

// ClaimOffer moves an open offer to claimed exactly once.
func (s *Store) ClaimOffer(ctx context.Context, id, userID, deviceID, claim string) error {
	res, err := s.db.ExecContext(ctx,
		`UPDATE pair_offers SET status='claimed', user_id=?, device_id=?, claim=? WHERE id=? AND status='open' AND expires_at>?`,
		userID, deviceID, claim, id, time.Now().Unix())
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrNotFound
	}
	return nil
}

func (s *Store) DeleteOffer(ctx context.Context, id string) {
	_, _ = s.db.ExecContext(ctx, `DELETE FROM pair_offers WHERE id=?`, id)
}

// ---- invites (guest links made at a computer; see docs/superpowers/plans/2026-12-08-invites.md) ----

// Invite lets one guest watch (and maybe control) one computer until it expires. The server holds only the
// hash of the guest token; the pairing secret stays in the link's fragment.
type Invite struct {
	ID        string
	DeviceID  string
	TokenHash string
	ExpiresAt time.Time
	UsedAt    time.Time // first guest connection; zero = not used yet
}

// MaxInviteTTL caps how long an invite can be open (the panel offers 30 min, 1 h and 4 h).
const MaxInviteTTL = 4*time.Hour + time.Minute

func (s *Store) CreateInvite(ctx context.Context, in Invite) error {
	_, _ = s.db.ExecContext(ctx, `DELETE FROM invites WHERE expires_at<?`, time.Now().Unix()) // housekeeping
	_, err := s.db.ExecContext(ctx, `INSERT INTO invites(id,device_id,token_hash,expires_at) VALUES(?,?,?,?)`,
		in.ID, in.DeviceID, in.TokenHash, in.ExpiresAt.Unix())
	return err
}

// GetInvite returns an invite that hasn't expired.
func (s *Store) GetInvite(ctx context.Context, id string) (Invite, error) {
	var in Invite
	var exp, used int64
	err := s.db.QueryRowContext(ctx,
		`SELECT id,device_id,token_hash,expires_at,used_at FROM invites WHERE id=? AND expires_at>?`, id, time.Now().Unix()).
		Scan(&in.ID, &in.DeviceID, &in.TokenHash, &exp, &used)
	if errors.Is(err, sql.ErrNoRows) {
		return in, ErrNotFound
	}
	in.ExpiresAt = time.Unix(exp, 0)
	if used > 0 {
		in.UsedAt = time.Unix(used, 0)
	}
	return in, err
}

func (s *Store) MarkInviteUsed(ctx context.Context, id string) {
	_, _ = s.db.ExecContext(ctx, `UPDATE invites SET used_at=? WHERE id=? AND used_at=0`, time.Now().Unix(), id)
}

// DeleteInvite removes one of a device's invites; ErrNotFound if it has none by that id.
func (s *Store) DeleteInvite(ctx context.Context, id, deviceID string) error {
	res, err := s.db.ExecContext(ctx, `DELETE FROM invites WHERE id=? AND device_id=?`, id, deviceID)
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrNotFound
	}
	return nil
}
