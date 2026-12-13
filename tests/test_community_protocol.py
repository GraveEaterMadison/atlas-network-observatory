import unittest
from datetime import datetime, timezone

from community.protocol import (
    ProtocolError, create_rotation_statement, generate_keypair, sign_report,
    verify_report, verify_rotation_statement,
)


class CommunityProtocolTests(unittest.TestCase):
    def setUp(self):
        self.private, self.public = generate_keypair()
        self.now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
        self.payload = {
            "protocol_version": 1,
            "node_id": "node-test-001",
            "issued_at": "2026-12-13T11:59:00Z",
            "expires_at": "2026-12-13T12:09:00Z",
            "measurements": [{
                "kind": "ping", "target_id": "atlas-target-01",
                "values": {"rtt_ms": 12.5, "loss_pct": 0, "success": True, "sample_count": 4},
            }],
        }

    def test_sign_and_verify_report(self):
        report = sign_report(self.payload, self.private)
        self.assertTrue(verify_report(report, self.public, now=self.now))

    def test_tampered_report_is_rejected(self):
        report = sign_report(self.payload, self.private)
        report["measurements"][0]["values"]["rtt_ms"] = 99
        with self.assertRaisesRegex(ProtocolError, "signature"):
            verify_report(report, self.public, now=self.now)

    def test_revoked_node_is_rejected(self):
        report = sign_report(self.payload, self.private)
        with self.assertRaisesRegex(ProtocolError, "revoked"):
            verify_report(report, self.public, revoked_node_ids={"node-test-001"}, now=self.now)

    def test_expired_report_is_rejected(self):
        report = sign_report(self.payload, self.private)
        later = datetime(2026, 12, 13, 13, 0, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ProtocolError, "expired"):
            verify_report(report, self.public, now=later)

    def test_raw_payload_fields_are_rejected(self):
        payload = dict(self.payload)
        payload["url"] = "https://example.com/private?token=secret"
        with self.assertRaisesRegex(ProtocolError, "fields"):
            sign_report(payload, self.private)

    def test_rotation_requires_old_key_signature(self):
        _, new_public = generate_keypair()
        statement = create_rotation_statement(
            "node-test-001", self.private, new_public, "2026-12-13T12:00:00Z")
        self.assertTrue(verify_rotation_statement(statement, self.public))
        statement["new_key_id"] = "0" * 64
        with self.assertRaisesRegex(ProtocolError, "signature"):
            verify_rotation_statement(statement, self.public)

    def test_rotation_rejects_wrong_old_key(self):
        _, other_public = generate_keypair()
        _, new_public = generate_keypair()
        statement = create_rotation_statement(
            "node-test-001", self.private, new_public, "2026-12-13T12:00:00Z")
        with self.assertRaisesRegex(ProtocolError, "registered key"):
            verify_rotation_statement(statement, other_public)


if __name__ == "__main__":
    unittest.main()
