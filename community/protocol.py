"""Canonical Ed25519-signed reports for opt-in ATLAS community nodes.

This module verifies reports; it does not transmit them or run measurements.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re

import rfc8785
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

PROTOCOL_VERSION = 2
MAX_REPORT_BYTES = 64 * 1024
MAX_REPORT_LIFETIME_SECONDS = 3600
CLOCK_SKEW_SECONDS = 300
OPAQUE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
ALLOWED_KINDS = {"ping", "dns", "tls", "http"}
ALLOWED_FIELDS = {
    "ping": {"rtt_ms", "loss_pct", "success", "sample_count"},
    "dns": {"answer_count", "success", "sample_count"},
    "tls": {"success", "handshake_ms", "tls_version", "sample_count"},
    "http": {"success", "status_code", "latency_ms", "sample_count"},
}
COUNT_FIELDS = {"sample_count", "answer_count", "status_code"}


class ProtocolError(ValueError):
    """A report or credential transition violates the public protocol."""


def canonical_json(value: dict[str, Any]) -> bytes:
    try:
        # RFC 8785 uses ECMAScript number serialization, so Python and the
        # Cloudflare Worker sign exactly the same bytes (including 10.0 -> 10).
        return rfc8785.dumps(value)
    except Exception as exc:
        raise ProtocolError("payload is not canonical-JSON serializable") from exc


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
    if not isinstance(payload, dict) or set(payload) != {
        "protocol_version", "node_id", "issued_at", "expires_at", "measurements"
    }:
        raise ProtocolError("unexpected or missing report fields")
    if type(payload["protocol_version"]) is not int or payload["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported protocol version")
    node_id = payload["node_id"]
    if not isinstance(node_id, str) or not OPAQUE_ID.fullmatch(node_id) or len(node_id) > 64:
        raise ProtocolError("node_id must be a non-empty opaque identifier")
    issued, expires = _parse_time(payload["issued_at"]), _parse_time(payload["expires_at"])
    lifetime = (expires - issued).total_seconds()
    if lifetime <= 0 or lifetime > MAX_REPORT_LIFETIME_SECONDS:
        raise ProtocolError("report expiry must be after issue time and within one hour")
    measurements = payload["measurements"]
    if not isinstance(measurements, list) or len(measurements) > 100:
        raise ProtocolError("measurements must be a list of at most 100 entries")
    for item in measurements:
        if not isinstance(item, dict) or set(item) != {"kind", "target_id", "values"}:
            raise ProtocolError("measurement contains unsupported or missing fields")
        kind, target_id, values = item["kind"], item["target_id"], item["values"]
        if not isinstance(kind, str) or kind not in ALLOWED_KINDS:
            raise ProtocolError("unsupported measurement kind")
        if not isinstance(target_id, str) or not OPAQUE_ID.fullmatch(target_id):
            raise ProtocolError("target_id must be an opaque registry identifier")
        if not isinstance(values, dict) or not values or set(values) - ALLOWED_FIELDS[kind]:
            raise ProtocolError("measurement values contain unsupported fields")
        for key, value in values.items():
            if key == "success":
                if type(value) is not bool:
                    raise ProtocolError("success must be boolean")
                continue
            if key == "tls_version":
                if not isinstance(value, str) or not re.fullmatch(r"TLSv1\.[23]", value):
                    raise ProtocolError("invalid TLS version")
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ProtocolError("measurement values must be numeric or explicitly boolean")
            try:
                finite = math.isfinite(value)
            except (OverflowError, TypeError):
                finite = False
            if not finite or value < 0 or value > 9007199254740991:
                raise ProtocolError("measurement values must be finite, non-negative and within the safe numeric range")
            if key in COUNT_FIELDS and type(value) is not int:
                raise ProtocolError("count and status fields must be integers")
            if key == "loss_pct" and value > 100:
                raise ProtocolError("loss_pct must be between 0 and 100")
            if key == "status_code" and not 100 <= value <= 599:
                raise ProtocolError("status_code must be an HTTP status code")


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
    try:
        key = serialization.load_pem_public_key(public_key_pem)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise ProtocolError("invalid public key encoding") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ProtocolError("only Ed25519 public keys are accepted")
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()


def sign_report(payload: dict[str, Any], private_key_pem: bytes) -> dict[str, Any]:
    _validate_payload(payload)
    private = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(private, Ed25519PrivateKey):
        raise ProtocolError("only Ed25519 private keys are accepted")
    signature = private.sign(canonical_json(payload))
    public_pem = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    signed = dict(payload)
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
    if not isinstance(node_id, str) or not OPAQUE_ID.fullmatch(node_id) or len(node_id) > 64:
        raise ProtocolError("node_id must be a non-empty opaque identifier")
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
    if type(statement["protocol_version"]) is not int or statement["protocol_version"] != PROTOCOL_VERSION:
        raise ProtocolError("unsupported rotation protocol")
    if not isinstance(statement["node_id"], str) or not OPAQUE_ID.fullmatch(statement["node_id"]):
        raise ProtocolError("invalid node identifier")
    issued_at = _parse_time(statement["issued_at"])
    now = datetime.now(timezone.utc)
    if (issued_at - now).total_seconds() > CLOCK_SKEW_SECONDS:
        raise ProtocolError("rotation proof is dated too far in the future")
    if (now - issued_at).total_seconds() > 600:
        raise ProtocolError("rotation proof has expired")
    if statement["old_key_id"] != public_key_fingerprint(old_public_key_pem):
        raise ProtocolError("rotation does not match the currently registered key")
    if not isinstance(statement["new_key_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", statement["new_key_id"]):
        raise ProtocolError("invalid replacement key fingerprint")
    public = serialization.load_pem_public_key(old_public_key_pem)
    if not isinstance(public, Ed25519PublicKey):
        raise ProtocolError("only Ed25519 public keys are accepted")
    body = {key: statement[key] for key in expected - {"signature"}}
    try:
        public.verify(base64.b64decode(statement["signature"], validate=True), canonical_json(body))
    except Exception as exc:
        raise ProtocolError("invalid credential-rotation signature") from exc
    return True
