"""Canonical Ed25519-signed reports for opt-in ATLAS community nodes.

This module verifies reports; it does not transmit them or run measurements.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

PROTOCOL_VERSION = 1
MAX_REPORT_BYTES = 64 * 1024
MAX_REPORT_LIFETIME_SECONDS = 3600
CLOCK_SKEW_SECONDS = 300
ALLOWED_KINDS = {"ping", "dns", "tls", "http"}
ALLOWED_FIELDS = {
    "ping": {"rtt_ms", "loss_pct", "success", "sample_count"},
    "dns": {"answer_count", "success", "sample_count"},
    "tls": {"success", "handshake_ms", "tls_version", "sample_count"},
    "http": {"success", "status_code", "latency_ms", "sample_count"},
}


class ProtocolError(ValueError):
    """A report or credential transition violates the public protocol."""


def canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _parse_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ProtocolError("timestamps must be ISO-8601 strings")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProtocolError("invalid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ProtocolError("timestamps must include a timezone")
    return parsed.astimezone(timezone.utc)


def _validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != {"protocol_version", "node_id", "issued_at", "expires_at", "measurements"}:
        raise ProtocolError("unexpected or missing report fields")
    if payload["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported protocol version")
    node_id = payload["node_id"]
    if not isinstance(node_id, str) or not 1 <= len(node_id) <= 64:
        raise ProtocolError("node_id must be a non-empty opaque identifier")
    issued, expires = _parse_time(payload["issued_at"]), _parse_time(payload["expires_at"])
    lifetime = (expires - issued).total_seconds()
    if lifetime <= 0 or lifetime > MAX_REPORT_LIFETIME_SECONDS:
        raise ProtocolError("report expiry must be after issue time and within one hour")
    measurements = payload["measurements"]
    if not isinstance(measurements, list) or len(measurements) > 100:
        raise ProtocolError("measurements must be a list of at most 100 entries")
    for item in measurements:
        if not isinstance(item, dict) or set(item) - {"kind", "target_id", "values"}:
            raise ProtocolError("measurement contains unsupported fields")
        kind, target_id, values = item.get("kind"), item.get("target_id"), item.get("values")
        if kind not in ALLOWED_KINDS:
            raise ProtocolError("unsupported measurement kind")
        if not isinstance(target_id, str) or not 1 <= len(target_id) <= 80:
            raise ProtocolError("target_id must be an opaque registry identifier")
        if not isinstance(values, dict) or not values or set(values) - ALLOWED_FIELDS[kind]:
            raise ProtocolError("measurement values contain unsupported fields")
        for key, value in values.items():
            if isinstance(value, bool):
                continue
            if key == "tls_version":
                if not isinstance(value, str) or len(value) > 24:
                    raise ProtocolError("invalid TLS version")
            elif not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ProtocolError("measurement values must be finite numbers or booleans")
            elif value < 0:
                raise ProtocolError("measurement values cannot be negative")
            if key in {"sample_count", "answer_count", "status_code"} and isinstance(value, float) and not value.is_integer():
                raise ProtocolError("count and status fields must be integers")


def generate_keypair() -> tuple[bytes, bytes]:
    private = Ed25519PrivateKey.generate()
    private_pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_pem, public_pem


def public_key_fingerprint(public_key_pem: bytes) -> str:
    key = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(key, Ed25519PublicKey):
        raise ProtocolError("only Ed25519 public keys are accepted")
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()


def sign_report(payload: dict[str, Any], private_key_pem: bytes) -> dict[str, Any]:
    _validate_payload(payload)
    private = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(private, Ed25519PrivateKey):
        raise ProtocolError("only Ed25519 private keys are accepted")
    signed = dict(payload)
    signature = private.sign(canonical_json(payload))
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signed["key_id"] = public_key_fingerprint(public_pem)
    signed["signature"] = base64.b64encode(signature).decode("ascii")
    if len(canonical_json(signed)) > MAX_REPORT_BYTES:
        raise ProtocolError("signed report exceeds 64 KiB")
    return signed


def verify_report(report: dict[str, Any], public_key_pem: bytes, *,
                  revoked_node_ids: set[str] | None = None,
                  now: datetime | None = None) -> bool:
    if not isinstance(report, dict):
        raise ProtocolError("report must be a JSON object")
    expected = {"protocol_version", "node_id", "issued_at", "expires_at",
                "measurements", "key_id", "signature"}
    if set(report) != expected:
        raise ProtocolError("unexpected or missing signed-report fields")
    if len(canonical_json(report)) > MAX_REPORT_BYTES:
        raise ProtocolError("signed report exceeds 64 KiB")
    payload = {key: report[key] for key in
               ("protocol_version", "node_id", "issued_at", "expires_at", "measurements")}
    _validate_payload(payload)
    if report["node_id"] in (revoked_node_ids or set()):
        raise ProtocolError("node has been revoked")
    if report["key_id"] != public_key_fingerprint(public_key_pem):
        raise ProtocolError("report key fingerprint does not match registered key")
    current = now or datetime.now(timezone.utc)
    issued, expires = _parse_time(report["issued_at"]), _parse_time(report["expires_at"])
    if (issued - current).total_seconds() > CLOCK_SKEW_SECONDS:
        raise ProtocolError("report issue time is too far in the future")
    if (current - expires).total_seconds() > CLOCK_SKEW_SECONDS:
        raise ProtocolError("report has expired")
    public = serialization.load_pem_public_key(public_key_pem)
    if not isinstance(public, Ed25519PublicKey):
        raise ProtocolError("only Ed25519 public keys are accepted")
    try:
        public.verify(base64.b64decode(report["signature"], validate=True), canonical_json(payload))
    except Exception as exc:
        raise ProtocolError("invalid report signature") from exc
    return True


def create_rotation_statement(node_id: str, old_private_key_pem: bytes,
                              new_public_key_pem: bytes, issued_at: str) -> dict[str, str | int]:
    """Create an old-key-signed proof authorizing a replacement public key."""
    _parse_time(issued_at)
    old = serialization.load_pem_private_key(old_private_key_pem, password=None)
    if not isinstance(old, Ed25519PrivateKey):
        raise ProtocolError("only Ed25519 private keys are accepted")
    body = {
        "protocol_version": PROTOCOL_VERSION,
        "node_id": node_id,
        "old_key_id": public_key_fingerprint(old.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)),
        "new_key_id": public_key_fingerprint(new_public_key_pem),
        "issued_at": issued_at,
    }
    body["signature"] = base64.b64encode(old.sign(canonical_json(body))).decode("ascii")
    return body


def verify_rotation_statement(statement: dict[str, Any], old_public_key_pem: bytes) -> bool:
    expected = {"protocol_version", "node_id", "old_key_id", "new_key_id", "issued_at", "signature"}
    if not isinstance(statement, dict) or set(statement) != expected:
        raise ProtocolError("invalid rotation statement fields")
    _parse_time(statement["issued_at"])
    if statement["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported rotation protocol")
    if statement["old_key_id"] != public_key_fingerprint(old_public_key_pem):
        raise ProtocolError("rotation does not match the currently registered key")
    public = serialization.load_pem_public_key(old_public_key_pem)
    if not isinstance(public, Ed25519PublicKey):
        raise ProtocolError("only Ed25519 public keys are accepted")
    body = {key: statement[key] for key in expected - {"signature"}}
    try:
        public.verify(base64.b64decode(statement["signature"], validate=True), canonical_json(body))
    except Exception as exc:
        raise ProtocolError("invalid credential-rotation signature") from exc
    return True
