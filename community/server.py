"""WSGI API for the ATLAS community registry.

This is a reference service, not a turnkey public deployment. Run behind a
hardened TLS reverse proxy and persistent, access-controlled storage.
"""
from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path
from wsgiref.simple_server import make_server

from community.registry import Registry, RegistryError

MAX_BODY = 64 * 1024
NODE_ID = re.compile(r"^[a-f0-9]{32}$")


def create_app(registry: Registry, *, admin_token: str, enrollment_token: str):
    if len(admin_token) < 32 or len(enrollment_token) < 32:
        raise ValueError("admin and enrollment tokens must each be at least 32 characters")

    def response(start_response, status, body):
        payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        start_response(status, [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(payload))), ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
        ])
        return [payload]

    def app(environ, start_response):
        method, path = environ.get("REQUEST_METHOD", "GET"), environ.get("PATH_INFO", "/")
        try:
            if method == "GET" and path == "/health":
                return response(start_response, "200 OK", {"status": "ok", "protocol": 1})
            if not registry.consume_rate_limit("global"):
                return response(start_response, "429 Too Many Requests", {"error": "rate limit exceeded"})
            length = environ.get("CONTENT_LENGTH", "")
            if method in {"POST", "PUT", "PATCH"} and not length:
                return response(start_response, "411 Length Required", {"error": "content length required"})
            if length and (not length.isdigit() or int(length) > MAX_BODY):
                return response(start_response, "413 Payload Too Large", {"error": "request too large"})
            raw = environ["wsgi.input"].read(int(length)) if length else b""
            data = json.loads(raw) if raw else {}
            if not isinstance(data, dict):
                return response(start_response, "400 Bad Request", {"error": "JSON object required"})
            auth = environ.get("HTTP_AUTHORIZATION", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""

            if method == "POST" and path == "/v1/enroll":
                if not hmac.compare_digest(token, enrollment_token):
                    return response(start_response, "401 Unauthorized", {"error": "unauthorized"})
                key = data.get("public_key_pem")
                if not isinstance(key, str) or len(key) > 4096:
                    return response(start_response, "400 Bad Request", {"error": "invalid public key"})
                node_id = registry.enroll(key.encode())
                return response(start_response, "201 Created", {"node_id": node_id})

            if method == "POST" and path == "/v1/reports":
                report = data.get("report")
                if not isinstance(report, dict):
                    return response(start_response, "400 Bad Request", {"error": "report must be an object"})
                node_id = report.get("node_id", "")
                if not isinstance(node_id, str) or not registry.consume_rate_limit("node:" + node_id):
                    return response(start_response, "429 Too Many Requests", {"error": "node rate limit exceeded"})
                report_id = registry.submit_report(report)
                return response(start_response, "201 Created", {"report_id": report_id})

            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["v1", "nodes"] and parts[3] in {"revoke", "delete"}:
                if not hmac.compare_digest(token, admin_token):
                    return response(start_response, "401 Unauthorized", {"error": "unauthorized"})
                node_id, action = parts[2], parts[3]
                if not NODE_ID.fullmatch(node_id):
                    return response(start_response, "404 Not Found", {"error": "not found"})
                if method != "POST":
                    return response(start_response, "405 Method Not Allowed", {"error": "method not allowed"})
                if action == "revoke":
                    registry.revoke(node_id, data.get("reason_code", "operator_request"))
                    return response(start_response, "200 OK", {"revoked": True})
                deleted = registry.delete_contributions(node_id)
                return response(start_response, "200 OK", {"deleted_reports": deleted})

            if method == "GET" and path == "/v1/revocations":
                return response(start_response, "200 OK", registry.public_revocations())
            return response(start_response, "404 Not Found", {"error": "not found"})
        except (json.JSONDecodeError, UnicodeDecodeError):
            return response(start_response, "400 Bad Request", {"error": "invalid JSON"})
        except RegistryError as exc:
            return response(start_response, "400 Bad Request", {"error": str(exc)})
        except Exception:
            return response(start_response, "500 Internal Server Error", {"error": "internal server error"})

    return app


def main():
    admin = os.environ.get("ATLAS_ADMIN_TOKEN", "")
    enrollment = os.environ.get("ATLAS_ENROLLMENT_TOKEN", "")
    database = os.environ.get("ATLAS_REGISTRY_DB", "atlas-registry.sqlite3")
    host = os.environ.get("ATLAS_REGISTRY_HOST", "127.0.0.1")
    port = int(os.environ.get("ATLAS_REGISTRY_PORT", "8765"))
    registry = Registry(Path(database))
    app = create_app(registry, admin_token=admin, enrollment_token=enrollment)
    with make_server(host, port, app) as server:
        print(f"ATLAS registry listening on {host}:{port}; place behind a TLS reverse proxy")
        server.serve_forever()


if __name__ == "__main__":
    main()
