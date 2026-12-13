import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO

from community.protocol import generate_keypair, sign_report, create_rotation_statement
from community.registry import Registry, RegistryError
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
            "protocol_version": 1, "node_id": self.node,
            "issued_at": self.issued, "expires_at": self.expires,
            "measurements": [{"kind": "ping", "target_id": "target-1",
                              "values": {"rtt_ms": 10.0, "success": True}}],
        }

    def tearDown(self):
        self.tmp.cleanup()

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

    def test_delete_contributions_preserves_lifecycle_audit(self):
        self.registry.submit_report(sign_report(self.payload, self.private))
        self.assertEqual(self.registry.delete_contributions(self.node), 1)
        with self.registry._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)
            self.assertTrue(db.execute(
                "SELECT 1 FROM lifecycle_events WHERE event_type='contributions_deleted'").fetchone())
        with self.registry._connection() as db:
            self.assertIsNotNone(db.execute(
                "SELECT revoked_at FROM nodes WHERE node_id=?", (self.node,)).fetchone()["revoked_at"])
        with self.assertRaisesRegex(RegistryError, "revoked"):
            self.registry.submit_report(sign_report(self.payload, self.private))

    def test_rate_limit_is_persistent_and_enforced(self):
        limited = Registry(self.tmp.name + "/limited.sqlite3", rate_limit=1, rate_window=3600)
        self.assertTrue(limited.consume_rate_limit("node:test"))
        self.assertFalse(limited.consume_rate_limit("node:test"))

    def test_wsgi_requires_auth_for_enrollment(self):
        app = create_app(self.registry, admin_token="a" * 40, enrollment_token="e" * 40)
        status = []
        def start_response(s, headers): status.append(s)
        environ = {"REQUEST_METHOD":"POST","PATH_INFO":"/v1/enroll","CONTENT_LENGTH":"2",
                   "wsgi.input":BytesIO(b"{}"),"HTTP_AUTHORIZATION":"Bearer wrong"}
        list(app(environ, start_response))
        self.assertEqual(status[0], "401 Unauthorized")

    def test_wsgi_rejects_unbounded_or_missing_body_length(self):
        app = create_app(self.registry, admin_token="a" * 40, enrollment_token="e" * 40)
        status = []
        def start_response(s, headers): status.append(s)
        environ = {"REQUEST_METHOD":"POST","PATH_INFO":"/v1/enroll","CONTENT_LENGTH":"",
                   "wsgi.input":BytesIO(b"{}")}
        list(app(environ, start_response))
        self.assertEqual(status[0], "411 Length Required")


if __name__ == "__main__":
    unittest.main()
