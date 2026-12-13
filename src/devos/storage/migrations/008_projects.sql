-- Projects (0.5): a project is an entity; what an item means to a project lives on the membership.
-- project_events is the append-only history; project_members is its current-state projection.
INSERT OR IGNORE INTO entity_types VALUES ('project',1);
INSERT OR IGNORE INTO entity_types VALUES ('experiment',1);
CREATE TABLE project_state (
  project_id TEXT PRIMARY KEY REFERENCES entities(id),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived')),
  color TEXT NOT NULL DEFAULT 'blue',
  sort_order INTEGER NOT NULL DEFAULT 0,
  archived_at TEXT
);
CREATE TABLE project_members (
  project_id TEXT NOT NULL REFERENCES entities(id),
  entity_id TEXT NOT NULL REFERENCES entities(id),
  role TEXT CHECK(role IS NULL OR role IN ('source','reference','output')),
  note TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(tags_json)),
  added_at TEXT NOT NULL,
  added_by TEXT NOT NULL,
  PRIMARY KEY(project_id,entity_id)
);
CREATE INDEX project_members_entity ON project_members(entity_id);
CREATE TABLE project_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL REFERENCES entities(id),
  entity_id TEXT REFERENCES entities(id),
  kind TEXT NOT NULL CHECK(kind IN ('project_created','project_renamed','project_archived','project_unarchived',
    'member_added','member_removed','role_changed','note_changed','member_merged',
    'decision_state_changed','experiment_logged','experiment_updated')),
  actor TEXT NOT NULL,
  at TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(payload_json))
);
CREATE INDEX project_events_project ON project_events(project_id,seq);
CREATE INDEX project_events_entity ON project_events(entity_id,project_id,seq);
-- The log is append-only: history is never rewritten.
CREATE TRIGGER project_events_no_update BEFORE UPDATE ON project_events
BEGIN SELECT RAISE(ABORT,'project_events is append-only'); END;
CREATE TRIGGER project_events_no_delete BEFORE DELETE ON project_events
BEGIN SELECT RAISE(ABORT,'project_events is append-only'); END;
