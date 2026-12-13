-- Browser extension capture (0.6): saved web pages, paired extension tokens, one-time pairing codes.
INSERT OR IGNORE INTO entity_types VALUES ('web_page',1);
-- Only a SHA-256 hash of each token is stored. A revoked token stays listed with its revoke time.
CREATE TABLE extension_tokens (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);
-- A pairing code lives ten minutes, works once, and dies after five wrong guesses.
CREATE TABLE pairing_codes (
  code_hash TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at REAL NOT NULL,
  failed_attempts INTEGER NOT NULL DEFAULT 0,
  used_at TEXT
);
