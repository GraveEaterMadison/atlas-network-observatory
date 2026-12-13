import json
import tempfile
import unittest
from datetime import datetime, timezone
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
        self.payload = {
            "protocol_version": 1, "node_id": self.node,
            "issued_at": "2026-12-13T11:59:00Z",
            "expires_at": "2026-12-13T12:09:00Z",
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

    def test_revocation_blocks_new_reports(self):
        self.registry.revoke(self.node)
        self.assertIn(self.node, [x["node_id"] for x in self.registry.public_revocations()["revoked_nodes"]])
        with self.assertRaisesRegex(RegistryError, "revoked"):
            self.registry.submit_report(sign_report(self.payload, self.private))

    def test_rotation_switches_active_key(self):
        new_private, new_public = generate_keypair()
        statement = create_rotation_statement(
            self.node, self.private, new_public, "2026-12-13T12:00:00Z")
        self.registry.rotate_key(self.node, statement, new_public)
        report = sign_report(self.payload, new_private)
        self.assertTrue(self.registry.submit_report(report))

    def test_delete_contributions_preserves_lifecycle_audit(self):
        self.registry.submit_report(sign_report(self.payload, self.private))
        self.assertEqual(self.registry.delete_contributions(self.node), 1)
        with self.registry._connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 0)
            self.assertTrue(db.execute(
                "SELECT 1 FROM lifecycle_events WHERE event_type='contributions_deleted'").fetchone())

    def test_wsgi_requires_auth_for_enrollment(self):
        app = create_app(self.registry, admin_token="a" * 40, enrollment_token="e" * 40)
        status = []
        def start_response(s, headers): status.append(s)
        environ = {"REQUEST_METHOD":"POST","PATH_INFO":"/v1/enroll","CONTENT_LENGTH":"2",
                   "wsgi.input":BytesIO(b"{}"),"HTTP_AUTHORIZATION":"Bearer wrong"}
        list(app(environ, start_response))
        self.assertEqual(status[0], "401 Unauthorized")


if __name__ == "__main__":
    unittest.main()
