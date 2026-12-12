-- Importable bundles: one row per bundle written from a report, and one per bundle imported.
CREATE TABLE bundle_exports (
  id TEXT PRIMARY KEY,
  collection_id TEXT NOT NULL REFERENCES entities(id),
  created_at TEXT NOT NULL,
  manifest_sha256 TEXT NOT NULL,
  item_count INTEGER NOT NULL CHECK(item_count>=0),
  missing_count INTEGER NOT NULL CHECK(missing_count>=0),
  raw_included INTEGER NOT NULL CHECK(raw_included IN (0,1))
);
CREATE INDEX bundle_exports_collection ON bundle_exports(collection_id,created_at);
CREATE TABLE bundle_imports (
  id TEXT PRIMARY KEY,
  bundle_id TEXT NOT NULL,
  collection_id TEXT NOT NULL REFERENCES entities(id),
  job_id TEXT NOT NULL REFERENCES jobs(id),
  imported_at TEXT NOT NULL,
  manifest_sha256 TEXT NOT NULL,
  summary_json TEXT NOT NULL CHECK(json_valid(summary_json))
);
CREATE INDEX bundle_imports_collection ON bundle_imports(collection_id,imported_at);
