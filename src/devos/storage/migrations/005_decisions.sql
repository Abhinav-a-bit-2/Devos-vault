-- Decision records: why an option was chosen, the claims it rests on, and whether that evidence has changed.
INSERT OR IGNORE INTO entity_types VALUES ('decision',1);
CREATE TABLE decision_evidence (
  decision_id TEXT NOT NULL REFERENCES entities(id),
  claim_id TEXT NOT NULL REFERENCES claims(id),
  role TEXT NOT NULL CHECK(role IN ('supports','against')),
  note TEXT NOT NULL DEFAULT '',
  added_at TEXT NOT NULL,
  replaced_claim_id TEXT REFERENCES claims(id),
  PRIMARY KEY(decision_id,claim_id)
);
CREATE INDEX decision_evidence_claim ON decision_evidence(claim_id);
CREATE TABLE decision_state (
  decision_id TEXT PRIMARY KEY REFERENCES entities(id),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','needs_review','retired')),
  flagged_by_change_id TEXT REFERENCES change_events(id),
  reviewed_at TEXT
);
CREATE INDEX decision_status ON decision_state(status);
CREATE TABLE decision_flags (
  decision_id TEXT NOT NULL REFERENCES entities(id),
  change_id TEXT NOT NULL REFERENCES change_events(id),
  reason TEXT NOT NULL CHECK(reason IN ('evidence','chosen','rejected')),
  claim_id TEXT REFERENCES claims(id),
  flagged_at TEXT NOT NULL,
  cleared_at TEXT,
  PRIMARY KEY(decision_id,change_id,reason)
);
CREATE INDEX decision_flags_change ON decision_flags(change_id);
