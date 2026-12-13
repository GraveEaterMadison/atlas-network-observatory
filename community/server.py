"""WSGI API for the ATLAS community registry.

Run Gunicorn behind a hardened TLS reverse proxy. The stdlib server is
development-only. No measurement execution occurs in this service.
"""
from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path
from wsgiref.simple_server import make_server

from community.registry import RateLimitError, Registry, RegistryError

MAX_BODY = 64 * 1024
NODE_ID = re.compile(r"^[a-f0-9]{32}$")


def create_app(registry: Registry, *, admin_token: str):
    if not isinstance(admin_token, str) or len(admin_token) < 32:
        raise ValueError("admin token must be at least 32 characters")

    def response(start_response, status, body):
        payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        start_response(status, [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
        ])
        return [payload]

    def app(environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "/")
        try:
            if method == "GET" and path == "/health":
                return response(start_response, "200 OK", {"status": "ok", "protocol": 1})
            # Coarse service-wide backstop; enforce client/IP limits at the trusted edge.
            if not registry.consume_rate_limit("global", limit=600):
                return response(start_response, "429 Too Many Requests", {"error": "service rate limit exceeded"})

            data = {}
            if method in {"POST", "PUT", "PATCH"}:
                length = environ.get("CONTENT_LENGTH", "")
                if not length:
                    return response(start_response, "411 Length Required", {"error": "content length required"})
                if not length.isdigit():
                    return response(start_response, "400 Bad Request", {"error": "invalid content length"})
                if len(length) > 10:
                    return response(start_response, "413 Payload Too Large", {"error": "request too large"})
                if int(length) > MAX_BODY:
                    return response(start_response, "413 Payload Too Large", {"error": "request too large"})
                content_type = environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
                if content_type != "application/json":
                    return response(start_response, "415 Unsupported Media Type", {"error": "application/json required"})
                raw = environ["wsgi.input"].read(int(length))
                if len(raw) != int(length):
                    return response(start_response, "400 Bad Request", {"error": "incomplete request body"})
                data = json.loads(raw)
                if not isinstance(data, dict):
                    return response(start_response, "400 Bad Request", {"error": "JSON object required"})

            auth = environ.get("HTTP_AUTHORIZATION", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            is_admin = hmac.compare_digest(token.encode("utf-8"), admin_token.encode("utf-8"))

            if method == "POST" and path == "/v1/invitations":
                if not is_admin:
                    return response(start_response, "401 Unauthorized", {"error": "unauthorized"})
                ttl = data.get("ttl_seconds", 3600)
                invitation, expires_at = registry.create_invitation(ttl_seconds=ttl)
                # The plaintext token is returned once and is never stored.
                return response(start_response, "201 Created", {
                    "invitation_token": invitation, "expires_at": expires_at,
                })

            if method == "POST" and path == "/v1/enroll":
                invitation = data.get("invitation_token")
                key = data.get("public_key_pem")
                if not isinstance(invitation, str) or not isinstance(key, str) or len(key) > 4096:
                    return response(start_response, "400 Bad Request", {"error": "invalid enrollment request"})
                node_id = registry.enroll_with_invitation(invitation, key.encode("utf-8"))
                return response(start_response, "201 Created", {"node_id": node_id})

            if method == "POST" and path == "/v1/reports":
                report = data.get("report")
                if not isinstance(report, dict):
                    return response(start_response, "400 Bad Request", {"error": "report must be an object"})
                report_id = registry.submit_report(report)
                return response(start_response, "201 Created", {"report_id": report_id})

            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["v1", "nodes"] and parts[3] == "rotate":
                node_id = parts[2]
                if method != "POST":
                    return response(start_response, "405 Method Not Allowed", {"error": "method not allowed"})
                if not NODE_ID.fullmatch(node_id):
                    return response(start_response, "404 Not Found", {"error": "not found"})
                statement, key = data.get("statement"), data.get("new_public_key_pem")
                if not isinstance(statement, dict) or not isinstance(key, str) or len(key) > 4096:
                    return response(start_response, "400 Bad Request", {"error": "invalid rotation request"})
                key_id = registry.rotate_key(node_id, statement, key.encode("utf-8"))
                return response(start_response, "200 OK", {"key_id": key_id})

            if len(parts) == 4 and parts[:2] == ["v1", "nodes"] and parts[3] in {"revoke", "delete"}:
                if not is_admin:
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
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            return response(start_response, "400 Bad Request", {"error": "invalid JSON"})
        except RateLimitError as exc:
            return response(start_response, "429 Too Many Requests", {"error": str(exc)})
        except RegistryError as exc:
            return response(start_response, "400 Bad Request", {"error": str(exc)})
        except Exception as exc:
            # Log only the exception class; never log credentials, bodies or exception text.
            errors = environ.get("wsgi.errors")
            if errors is not None:
                errors.write("ATLAS registry internal error: " + type(exc).__name__ + chr(10))
            return response(start_response, "500 Internal Server Error", {"error": "internal server error"})

    return app


def _application_from_environment():
    admin = os.environ.get("ATLAS_ADMIN_TOKEN", "")
    database = os.environ.get("ATLAS_REGISTRY_DB", "atlas-registry.sqlite3")
    return create_app(Registry(Path(database)), admin_token=admin)


class LazyApplication:
    """Load secrets and persistent registry at first WSGI request."""
    def __init__(self):
        self._app = None

    def __call__(self, environ, start_response):
        if self._app is None:
            self._app = _application_from_environment()
        return self._app(environ, start_response)


application = LazyApplication()


def main():
    # Development only. Production should use Gunicorn + TLS reverse proxy.
    host = os.environ.get("ATLAS_REGISTRY_HOST", "127.0.0.1")
    port = int(os.environ.get("ATLAS_REGISTRY_PORT", "8765"))
    with make_server(host, port, application) as server:
        print(f"Development server listening on {host}:{port}; not for public production use")
        server.serve_forever()


if __name__ == "__main__":
    main()
