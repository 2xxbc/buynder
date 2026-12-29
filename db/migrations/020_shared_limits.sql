-- 020_shared_limits.sql: login, signup, password and delete-account limits that all web workers share. Run it with the database script in db/ (it backs up first).
-- ADDITIVE ONLY: one new table, nothing existing is changed. Safe to run twice.
-- Until it runs, the site keeps today's limits (counted per worker, in memory). After it, the counts live here, so three workers count as one
-- and a restart no longer resets them.
-- Undo: db/undo/020_shared_limits_undo.sql
-- No address, email or username is stored: key_hash is a keyed hash (HMAC-SHA256 with the site's secret), so a row can't be turned back into
-- who it was about. Rows are deleted an hour after their window ends.
CREATE TABLE IF NOT EXISTS rate_counters (
    key_hash   CHAR(64) NOT NULL PRIMARY KEY,
    hits       INT      NOT NULL,
    expires_at BIGINT   NOT NULL,
    KEY idx_rate_expires (expires_at)
);
