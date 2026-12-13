CREATE TABLE IF NOT EXISTS nodes (node_id TEXT PRIMARY KEY, public_key_pem TEXT NOT NULL, key_id TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, revoked_at INTEGER);
CREATE TABLE IF NOT EXISTS reports (report_id TEXT PRIMARY KEY, node_id TEXT NOT NULL REFERENCES nodes(node_id), digest TEXT NOT NULL UNIQUE, issued_at TEXT NOT NULL, received_at INTEGER NOT NULL, report_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reports_node_idx ON reports(node_id);
CREATE TABLE IF NOT EXISTS rate_windows (subject TEXT NOT NULL, window_start INTEGER NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY(subject, window_start));
CREATE TABLE IF NOT EXISTS lifecycle_events (event_id INTEGER PRIMARY KEY AUTOINCREMENT, node_id TEXT NOT NULL, event_type TEXT NOT NULL, occurred_at INTEGER NOT NULL, details_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS enrollment_invitations (token_digest TEXT PRIMARY KEY, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, used_at INTEGER);
CREATE INDEX IF NOT EXISTS invitations_expiry_idx ON enrollment_invitations(expires_at, used_at);
