-- Change inbox: opt-in scheduled refresh (watches) and meaningful claim diffs (change_events).
CREATE TABLE watches (
  entity_id TEXT PRIMARY KEY REFERENCES entities(id),
  interval_seconds INTEGER NOT NULL CHECK(interval_seconds>=3600),
  next_due_at REAL NOT NULL,
  last_job_id TEXT REFERENCES jobs(id),
  enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
  created_at TEXT NOT NULL
);
CREATE INDEX watches_due ON watches(enabled,next_due_at);
CREATE TABLE change_events (
  id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES entities(id),
  edge_id TEXT REFERENCES edges(id), predicate TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('added','removed','changed')),
  old_claim_id TEXT REFERENCES claims(id), new_claim_id TEXT REFERENCES claims(id),
  source_id TEXT NOT NULL REFERENCES sources(id), attempt_id TEXT NOT NULL REFERENCES attempts(id),
  detected_at TEXT NOT NULL,
  significance TEXT NOT NULL CHECK(significance IN ('major','minor')),
  state TEXT NOT NULL DEFAULT 'unread' CHECK(state IN ('unread','seen','dismissed')),
  detail_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(detail_json)),
  CHECK(old_claim_id IS NOT NULL OR new_claim_id IS NOT NULL)
);
CREATE INDEX change_inbox ON change_events(state,detected_at);
CREATE INDEX change_entity ON change_events(entity_id,detected_at);
