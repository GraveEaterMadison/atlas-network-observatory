"""Transactional SQLite registry for opt-in community nodes.

Stores opaque node IDs, public keys, signed aggregate reports and lifecycle
timestamps. Invitation secrets are stored only as SHA-256 digests.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from community.protocol import (
    OPAQUE_ID, ProtocolError, public_key_fingerprint, verify_report, verify_rotation_statement,
)


class RegistryError(ValueError):
    pass


class RateLimitError(RegistryError):
    pass


class Registry:
    def __init__(self, database: str | Path, *, rate_limit: int = 60, rate_window: int = 60):
        if rate_limit < 1 or rate_window < 1:
            raise ValueError("rate limits must be positive")
        self.database = str(database)
        self.rate_limit = rate_limit
        self.rate_window = rate_window
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS nodes (
                    node_id TEXT PRIMARY KEY, public_key_pem BLOB NOT NULL,
                    key_id TEXT NOT NULL, created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL, revoked_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes(node_id),
                    digest TEXT NOT NULL UNIQUE, issued_at TEXT NOT NULL,
                    received_at INTEGER NOT NULL, report_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS reports_node_idx ON reports(node_id);
                CREATE UNIQUE INDEX IF NOT EXISTS nodes_key_id_unique ON nodes(key_id);
                CREATE TABLE IF NOT EXISTS rate_windows (
                    subject TEXT NOT NULL, window_start INTEGER NOT NULL, hits INTEGER NOT NULL,
                    PRIMARY KEY(subject, window_start)
                );
                CREATE TABLE IF NOT EXISTS lifecycle_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT NOT NULL,
                    event_type TEXT NOT NULL, occurred_at INTEGER NOT NULL, details_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS enrollment_invitations (
                    token_digest TEXT PRIMARY KEY, created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL, used_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS invitations_expiry_idx
                    ON enrollment_invitations(expires_at, used_at);
            """)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database, timeout=10, isolation_level="IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        return db

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        db = self._connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    def _event(self, db: sqlite3.Connection, node_id: str, event: str,
               details: dict[str, Any] | None = None) -> None:
        db.execute(
            "INSERT INTO lifecycle_events(node_id,event_type,occurred_at,details_json) VALUES(?,?,?,?)",
            (node_id, event, int(time.time()), json.dumps(details or {}, sort_keys=True)),
        )

    def _consume_rate_limit(self, db: sqlite3.Connection, subject: str, now: int,
                            limit: int | None = None) -> bool:
        effective_limit = self.rate_limit if limit is None else limit
        start = now - now % self.rate_window
        row = db.execute("SELECT hits FROM rate_windows WHERE subject=? AND window_start=?",
                         (subject, start)).fetchone()
        if row and row["hits"] >= effective_limit:
            return False
        db.execute("""INSERT INTO rate_windows(subject,window_start,hits) VALUES(?,?,1)
                      ON CONFLICT(subject,window_start) DO UPDATE SET hits=hits+1""",
                   (subject, start))
        db.execute("DELETE FROM rate_windows WHERE window_start < ?", (start - self.rate_window,))
        return True

    def consume_rate_limit(self, subject: str, *, limit: int | None = None) -> bool:
        if limit is not None and limit < 1:
            raise ValueError("rate limit must be positive")
        now = int(time.time())
        with self._connection() as db:
            return self._consume_rate_limit(db, subject, now, limit)

    def create_invitation(self, *, ttl_seconds: int = 3600) -> tuple[str, int]:
        if type(ttl_seconds) is not int or not 60 <= ttl_seconds <= 604800:
            raise RegistryError("invitation lifetime must be between 60 seconds and 7 days")
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self._connection() as db:
            db.execute(
                "INSERT INTO enrollment_invitations(token_digest,created_at,expires_at) VALUES(?,?,?)",
                (digest, now, now + ttl_seconds),
            )
            db.execute(
                """DELETE FROM enrollment_invitations
                   WHERE expires_at < ? AND (used_at IS NULL OR used_at < ?)""",
                (now, now - 30 * 86400),
            )
        return token, now + ttl_seconds

    def enroll_with_invitation(self, invitation_token: str, public_key_pem: bytes) -> str:
        if not isinstance(invitation_token, str) or not 32 <= len(invitation_token) <= 256:
            raise RegistryError("invalid or expired enrollment invitation")
        try:
            key_id = public_key_fingerprint(public_key_pem)
        except (ProtocolError, ValueError, TypeError) as exc:
            raise RegistryError("invalid Ed25519 public key") from exc
        try:
            digest = hashlib.sha256(invitation_token.encode("ascii", errors="strict")).hexdigest()
        except UnicodeEncodeError as exc:
            raise RegistryError("invalid or expired enrollment invitation") from exc
        now = int(time.time())
        node_id = uuid.uuid4().hex
        with self._connection() as db:
            invitation = db.execute(
                "SELECT expires_at,used_at FROM enrollment_invitations WHERE token_digest=?",
                (digest,),
            ).fetchone()
            if invitation is None or invitation["used_at"] is not None or invitation["expires_at"] <= now:
                raise RegistryError("invalid or expired enrollment invitation")
            updated = db.execute(
                "UPDATE enrollment_invitations SET used_at=? WHERE token_digest=? AND used_at IS NULL AND expires_at>?",
                (now, digest, now),
            )
            if updated.rowcount != 1:
                raise RegistryError("invalid or expired enrollment invitation")
            try:
                db.execute(
                    "INSERT INTO nodes(node_id,public_key_pem,key_id,created_at,updated_at) VALUES(?,?,?,?,?)",
                    (node_id, public_key_pem, key_id, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise RegistryError("public key is already registered") from exc
            self._event(db, node_id, "enrolled", {"key_id": key_id})
        return node_id

    def enroll(self, public_key_pem: bytes) -> str:
        """Internal/test enrollment helper; public API must use invitations."""
        try:
            key_id = public_key_fingerprint(public_key_pem)
        except (ProtocolError, ValueError, TypeError) as exc:
            raise RegistryError("invalid Ed25519 public key") from exc
        node_id, now = uuid.uuid4().hex, int(time.time())
        with self._connection() as db:
            try:
                db.execute("INSERT INTO nodes(node_id,public_key_pem,key_id,created_at,updated_at) VALUES(?,?,?,?,?)",
                           (node_id, public_key_pem, key_id, now, now))
            except sqlite3.IntegrityError as exc:
                raise RegistryError("public key is already registered") from exc
            self._event(db, node_id, "enrolled", {"key_id": key_id})
        return node_id

    def submit_report(self, report: dict[str, Any]) -> str:
        node_id = report.get("node_id") if isinstance(report, dict) else None
        if not isinstance(node_id, str) or not OPAQUE_ID.fullmatch(node_id) or len(node_id) > 64:
            raise RegistryError("invalid node identifier")
        now = int(time.time())
        with self._connection() as db:
            node = db.execute("SELECT * FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            if node is None:
                raise RegistryError("unknown node")
            if node["revoked_at"] is not None:
                raise RegistryError("node is revoked")
            try:
                verify_report(report, bytes(node["public_key_pem"]))
            except ProtocolError as exc:
                raise RegistryError(str(exc)) from exc
            if not self._consume_rate_limit(db, "node:" + node_id, now):
                raise RateLimitError("node rate limit exceeded")
            encoded = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
            digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
            report_id = uuid.uuid4().hex
            try:
                db.execute("""INSERT INTO reports(report_id,node_id,digest,issued_at,received_at,report_json)
                              VALUES(?,?,?,?,?,?)""",
                           (report_id, node_id, digest, report["issued_at"], now, encoded))
            except sqlite3.IntegrityError as exc:
                raise RegistryError("duplicate report") from exc
            self._event(db, node_id, "report_accepted", {"report_id": report_id})
            return report_id

    def rotate_key(self, node_id: str, statement: dict[str, Any], new_public_key_pem: bytes) -> str:
        if not isinstance(statement, dict):
            raise RegistryError("invalid credential rotation statement")
        try:
            new_key_id = public_key_fingerprint(new_public_key_pem)
        except (ProtocolError, ValueError, TypeError) as exc:
            raise RegistryError("invalid replacement Ed25519 public key") from exc
        if statement.get("new_key_id") != new_key_id or statement.get("node_id") != node_id:
            raise RegistryError("rotation statement does not match replacement key or node")
        now = int(time.time())
        with self._connection() as db:
            node = db.execute("SELECT * FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            if node is None or node["revoked_at"] is not None:
                raise RegistryError("unknown or revoked node")
            try:
                verify_rotation_statement(statement, bytes(node["public_key_pem"]))
            except ProtocolError as exc:
                raise RegistryError(str(exc)) from exc
            if not self._consume_rate_limit(db, "node:" + node_id, now):
                raise RateLimitError("node rate limit exceeded")
            try:
                db.execute("UPDATE nodes SET public_key_pem=?,key_id=?,updated_at=? WHERE node_id=?",
                           (new_public_key_pem, new_key_id, now, node_id))
            except sqlite3.IntegrityError as exc:
                raise RegistryError("replacement public key is already registered") from exc
            self._event(db, node_id, "key_rotated", {"key_id": new_key_id})
        return new_key_id

    def revoke(self, node_id: str, reason_code: str = "operator_request") -> None:
        if reason_code not in {"operator_request", "security_incident", "abuse", "policy_violation"}:
            raise RegistryError("invalid revocation reason code")
        with self._connection() as db:
            node = db.execute("SELECT revoked_at FROM nodes WHERE node_id=?", (node_id,)).fetchone()
            if node is None:
                raise RegistryError("unknown node")
            if node["revoked_at"] is None:
                now = int(time.time())
                db.execute("UPDATE nodes SET revoked_at=?,updated_at=? WHERE node_id=?", (now, now, node_id))
                self._event(db, node_id, "revoked", {"reason_code": reason_code})

    def delete_contributions(self, node_id: str) -> int:
        with self._connection() as db:
            if db.execute("SELECT 1 FROM nodes WHERE node_id=?", (node_id,)).fetchone() is None:
                raise RegistryError("unknown node")
            count = db.execute("SELECT COUNT(*) FROM reports WHERE node_id=?", (node_id,)).fetchone()[0]
            db.execute("DELETE FROM reports WHERE node_id=?", (node_id,))
            now = int(time.time())
            db.execute("UPDATE nodes SET revoked_at=COALESCE(revoked_at,?),updated_at=? WHERE node_id=?",
                       (now, now, node_id))
            self._event(db, node_id, "contributions_deleted", {"deleted_report_count": count})
            return int(count)

    def public_revocations(self) -> dict[str, Any]:
        with self._connection() as db:
            rows = db.execute("SELECT node_id,revoked_at FROM nodes WHERE revoked_at IS NOT NULL ORDER BY node_id").fetchall()
        return {"version": 1, "revoked_nodes": [
            {"node_id": row["node_id"], "revoked_at": row["revoked_at"]} for row in rows
        ]}
