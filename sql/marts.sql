-- Example marts and canonical tables

-- Canonical transactions derived from server-side logs (authoritative for finance)
CREATE TABLE IF NOT EXISTS transactions AS
SELECT
  transaction_id,
  user_id,
  MIN(ts) AS ts,
  SUM(amount) AS amount,
  'server' AS source
FROM staging_events
WHERE source = 'server' AND transaction_id IS NOT NULL
GROUP BY transaction_id, user_id;

-- User journey: order events per user
CREATE TABLE IF NOT EXISTS user_journey AS
SELECT id, source, event_type, ts, user_id, amount, transaction_id
FROM staging_events
ORDER BY user_id, ts;
