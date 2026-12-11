-- Review decisions: who resolved an identity review, how, and which entity resulted.
ALTER TABLE review_items ADD COLUMN decision TEXT CHECK(decision IS NULL OR decision IN ('merge','keep_separate'));
ALTER TABLE review_items ADD COLUMN decided_by TEXT;
ALTER TABLE review_items ADD COLUMN decided_at TEXT;
ALTER TABLE review_items ADD COLUMN result_entity_id TEXT REFERENCES entities(id);
CREATE INDEX entity_redirects ON entities(merged_into_id);
CREATE INDEX review_state ON review_items(state,created_at);
