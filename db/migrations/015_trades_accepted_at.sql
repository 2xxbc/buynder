-- 015_trades_accepted_at.sql: remember the exact moment (UTC) a trade was made by ACCEPTING a friend's offer, so each person sees THEIR OWN calendar day.
-- A NEW column, `accepted_at`, empty unless an offer was accepted. (The existing trades.created_at is NOT used: it is filled for every trade, also the hand-logged
-- ones, with the moment the row was written, and must never decide which day a trade shows.) Checked against db/schema.sql and migrations 008 to 014: no column
-- of this name exists anywhere. Additive only: old trades and hand-logged trades stay NULL and keep showing the date that was typed.
-- Until this runs the site works as before: accepting writes the accepting person's own day as trade_date.
-- Take a backup first. Undo: db/undo/015_trades_accepted_at_undo.sql
ALTER TABLE trades ADD COLUMN accepted_at DATETIME NULL;

-- Check:  SHOW COLUMNS FROM trades LIKE 'accepted_at';
