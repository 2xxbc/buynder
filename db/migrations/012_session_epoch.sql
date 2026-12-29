-- 012_session_epoch.sql: "sign out every other device" when a password is reset.
-- Run it with the database script in db/ (it backs up first).
-- The site keeps working before it runs: without the column nothing is checked and nobody is logged out.
--
-- session_epoch is a counter on each account. A login cookie remembers the number it was made with; a password
-- reset adds 1, so every older cookie stops working on its next request. Cookies made before this migration have no
-- number, which is read as 0, and every account starts at 0, so nobody is logged out by the migration itself.
ALTER TABLE users ADD COLUMN session_epoch INT NOT NULL DEFAULT 0;

-- Undo:
--   ALTER TABLE users DROP COLUMN session_epoch;
