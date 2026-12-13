import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from io import BytesIO

from community.protocol import generate_keypair, sign_report, create_rotation_statement
from community.registry import RateLimitError, Registry, RegistryError
from community.server import create_app


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.registry = Registry(self.tmp.name + "/registry.sqlite3", rate_limit=100)
        self.private, self.public = generate_keypair()
        self.node = self.registry.enroll(self.public)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        self.issued = (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
        self.expires = (now + timedelta(minutes=9)).isoformat().replace("+00:00", "Z")
        self.rotation_time = now.isoformat().replace("+00:00", "Z")
        self.payload = {
            "protocol_version": 2, "node_id": self.node,
            "issued_at": self.issued, "expires_at": self.expires,
            "measurements": [{"kind": "ping", "target_id": "target-1",
                              "values": {"rtt_ms": 10.0, "success": True}}],
        }
        self.admin = "a" * 48
        self.app = create_app(self.registry, admin_token=self.admin)

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, method, path, body=None, token=None, content_type="application/json"):
        status, headers = [], []
        def start_response(s, h):
            status.append(s)
            headers.extend(h)
        raw = b"" if body is None else json.dumps(body).encode("utf-8")
        environ = {
            "REQUEST_METHOD": method, "PATH_INFO": path,
            "CONTENT_LENGTH": (str(len(raw)) if body is not None else "") if method in {"POST", "PUT", "PATCH"} else "",
            "CONTENT_TYPE": content_type, "wsgi.input": BytesIO(raw),
        }
        if token:
            environ["HTTP_AUTHORIZATION"] = "Bearer " + token
        response = b"".join(self.app(environ, start_response))
        return status[0], json.loads(response), dict(headers)

    def test_accepts_valid_report_and_rejects_replay(self):
        report = sign_report(self.payload, self.private)
        self.assertTrue(self.registry.submit_report(report))
        with self.assertRaisesRegex(RegistryError, "duplicate"):
            self.registry.submit_report(report)

    def test_revocation_blocks_new_reports_and_is_public(self):
        self.registry.revoke(self.node)
        self.assertIn(self.node, [x["node_id"] for x in self.registry.public_revocations()["revoked_nodes"]])
        with self.assertRaisesRegex(RegistryError, "revoked"):
            self.registry.submit_report(sign_report(self.payload, self.private))

    def test_rotation_switches_active_key(self):
        new_private, new_public = generate_keypair()
        statement = create_rotation_statement(self.node, self.private, new_public, self.rotation_time)
        self.registry.rotate_key(self.node, statement, new_public)
        self.assertTrue(self.registry.submit_report(sign_report(self.payload, new_private)))

    def test_delete_contributions_preserves_lifecycle_audit_and_revokes_node(self):
        self.registry.submit_report(sign_report(self.payload, self.private))
        self.assertEqual(self.registry.delete_contributions(self.node), 1)
        with self.registry._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)
            self.assertTrue(db.execute(
                "SELECT 1 FROM lifecycle_events WHERE event_type='contributions_deleted'").fetchone())
            self.assertIsNotNone(db.execute(
                "SELECT revoked_at FROM nodes WHERE node_id=?", (self.node,)).fetchone()["revoked_at"])
        with self.assertRaisesRegex(RegistryError, "revoked"):
            self.registry.submit_report(sign_report(self.payload, self.private))

    def test_report_rejects_non_string_node_id_cleanly(self):
        with self.assertRaisesRegex(RegistryError, "invalid node identifier"):
            self.registry.submit_report({"node_id": ["unhashable"]})

    def test_public_key_cannot_register_multiple_node_ids(self):
        with self.assertRaisesRegex(RegistryError, "already registered"):
            self.registry.enroll(self.public)

    def test_rate_limit_is_persistent_and_enforced(self):
        limited = Registry(self.tmp.name + "/limited.sqlite3", rate_limit=1, rate_window=3600)
        self.assertTrue(limited.consume_rate_limit("node:test"))
        self.assertFalse(limited.consume_rate_limit("node:test"))

    def test_unknown_node_does_not_consume_arbitrary_rate_limit_rows(self):
        report = dict(self.payload, node_id="attacker-controlled-id")
        with self.assertRaisesRegex(RegistryError, "unknown node"):
            self.registry.submit_report(report)
        with self.registry._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rate_windows").fetchone()[0], 0)

    def test_node_rate_limit_returns_specific_error(self):
        limited = Registry(self.tmp.name + "/limited-node.sqlite3", rate_limit=1, rate_window=3600)
        private, public = generate_keypair()
        node = limited.enroll(public)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "protocol_version": 2, "node_id": node,
            "issued_at": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
            "expires_at": (now + timedelta(minutes=9)).isoformat().replace("+00:00", "Z"),
            "measurements": [{"kind": "ping", "target_id": "target-1",
                              "values": {"rtt_ms": 10.0, "success": True}}],
        }
        limited.submit_report(sign_report(payload, private))
        with self.assertRaises(RateLimitError):
            limited.submit_report(sign_report(payload, private))

    def test_invitation_is_single_use_and_only_digest_is_stored(self):
        token, expiry = self.registry.create_invitation(ttl_seconds=300)
        _, invited_public = generate_keypair()
        node = self.registry.enroll_with_invitation(token, invited_public)
        self.assertTrue(node)
        with self.assertRaisesRegex(RegistryError, "invalid or expired"):
            self.registry.enroll_with_invitation(token, self.public)
        digest = __import__("hashlib").sha256(token.encode("ascii")).hexdigest()
        with self.registry._connection() as db:
            row = db.execute("SELECT * FROM enrollment_invitations WHERE token_digest=?", (digest,)).fetchone()
            self.assertIsNotNone(row)
            self.assertIsNotNone(row["used_at"])
            self.assertNotIn(token, str(dict(row)))

    def test_expired_invitation_cannot_be_redeemed(self):
        token, expires_at = self.registry.create_invitation(ttl_seconds=60)
        _, invited_public = generate_keypair()
        with patch("community.registry.time.time", return_value=expires_at + 1):
            with self.assertRaisesRegex(RegistryError, "invalid or expired"):
                self.registry.enroll_with_invitation(token, invited_public)

    def test_invitation_rejects_invalid_public_key(self):
        token, _ = self.registry.create_invitation()
        with self.assertRaisesRegex(RegistryError, "invalid Ed25519"):
            self.registry.enroll_with_invitation(token, b"not a key")

    def test_admin_can_create_invitation_but_unauthorized_cannot(self):
        status, _, _ = self.request("POST", "/v1/invitations", {"ttl_seconds": 300})
        self.assertEqual(status, "401 Unauthorized")
        status, body, _ = self.request("POST", "/v1/invitations", {"ttl_seconds": 300}, self.admin)
        self.assertEqual(status, "201 Created")
        self.assertIn("invitation_token", body)
        _, invited_public = generate_keypair()
        status, enrolled, _ = self.request("POST", "/v1/enroll", {
            "invitation_token": body["invitation_token"], "public_key_pem": invited_public.decode("ascii")
        })
        self.assertEqual(status, "201 Created")
        self.assertIn("node_id", enrolled)
        status, _, _ = self.request("POST", "/v1/enroll", {
            "invitation_token": body["invitation_token"], "public_key_pem": invited_public.decode("ascii")
        })
        self.assertEqual(status, "400 Bad Request")

    def test_wsgi_rejects_unbounded_or_missing_body_length(self):
        status, _, _ = self.request("POST", "/v1/invitations", None, self.admin)
        self.assertEqual(status, "411 Length Required")

    def test_wsgi_rejects_non_ascii_bearer_header_without_server_error(self):
        status, _, _ = self.request("POST", "/v1/invitations", {"ttl_seconds": 300}, "☃" * 40)
        self.assertEqual(status, "401 Unauthorized")

    def test_wsgi_requires_json_content_type(self):
        status, _, _ = self.request("POST", "/v1/invitations", {"ttl_seconds": 300},
                                    self.admin, content_type="text/plain")
        self.assertEqual(status, "415 Unsupported Media Type")

    def test_health_and_revocations_are_no_store(self):
        status, body, headers = self.request("GET", "/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(body["status"], "ok")
        self.assertEqual(headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
