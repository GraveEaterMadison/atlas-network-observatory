-- Unique node key fingerprints prevent the same public key enrolling twice.
CREATE UNIQUE INDEX IF NOT EXISTS nodes_key_id_unique ON nodes(key_id);
-- Stable keyset pagination for the public report feed.
CREATE INDEX IF NOT EXISTS reports_received_idx ON reports(received_at DESC, report_id DESC);
