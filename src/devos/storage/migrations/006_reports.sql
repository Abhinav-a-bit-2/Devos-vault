-- Pinned reproducibility reports: one row per report generated from a collection, for traceability.
CREATE TABLE report_exports (
  id TEXT PRIMARY KEY,
  collection_id TEXT NOT NULL REFERENCES entities(id),
  created_at TEXT NOT NULL,
  json_sha256 TEXT NOT NULL,
  markdown_sha256 TEXT NOT NULL,
  item_count INTEGER NOT NULL CHECK(item_count>=0),
  missing_count INTEGER NOT NULL CHECK(missing_count>=0)
);
CREATE INDEX report_exports_collection ON report_exports(collection_id,created_at);
