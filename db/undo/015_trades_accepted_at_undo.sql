-- Undo for 015_trades_accepted_at.sql: drops the column. Every trade keeps its trade_date, so nothing is lost except the exact accept time.
-- This file is NOT in db/migrations on purpose, so the normal database script never runs it by accident. Run it by hand after taking a backup.
ALTER TABLE trades DROP COLUMN accepted_at;
