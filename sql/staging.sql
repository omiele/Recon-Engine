-- Staging table definitions (portable SQL)
CREATE TABLE IF NOT EXISTS staging_events (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  event_type TEXT,
  ts TEXT,
  user_id TEXT,
  amount REAL,
  transaction_id TEXT,
  raw_payload TEXT
);
