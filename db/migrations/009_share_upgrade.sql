-- 009_share_upgrade.sql: share links with limits, watchlist sharing, and per-link view tracking. Run it with the
-- migrate script in db/ (it backs up first). Undo at the bottom. Old links keep working exactly as they did:
-- the new columns default to "collection only, no watchlist, paid prices hidden, no viewer limit", and old links
-- keep showing trades (include_trades = 1 for them; new links turn it off).
--
-- share_links: what a link shows (include_*), whether the owner's "price paid" is visible (show_paid), and an
--   optional cap on how many DIFFERENT people can open it (max_viewers; NULL = no cap).
-- share_access (logged-in viewers): when they last opened it and how many times.
-- share_guests (logged-out viewers): one row per distinct guest. guest_hash is a salted hash of IP + browser,
--   different for every link, so guests can be counted but not followed from link to link or identified.
ALTER TABLE share_links
    ADD COLUMN include_collection TINYINT(1) NOT NULL DEFAULT 1,
    ADD COLUMN include_watchlist  TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN include_trades     TINYINT(1) NOT NULL DEFAULT 1,
    ADD COLUMN show_paid          TINYINT(1) NOT NULL DEFAULT 0,
    ADD COLUMN max_viewers        INT NULL;

ALTER TABLE share_access
    ADD COLUMN last_opened DATETIME NULL,
    ADD COLUMN views       INT NOT NULL DEFAULT 1;

CREATE TABLE share_guests (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    share_link_id INT      NOT NULL,
    guest_hash    CHAR(32) NOT NULL,
    first_opened  DATETIME NOT NULL,
    last_opened   DATETIME NOT NULL,
    views         INT      NOT NULL DEFAULT 1,
    UNIQUE KEY uq_share_guest (share_link_id, guest_hash),
    CONSTRAINT fk_guest_link FOREIGN KEY (share_link_id) REFERENCES share_links (id) ON DELETE CASCADE
);

-- Undo:
--   DROP TABLE share_guests;
--   ALTER TABLE share_access DROP COLUMN last_opened, DROP COLUMN views;
--   ALTER TABLE share_links DROP COLUMN include_collection, DROP COLUMN include_watchlist, DROP COLUMN include_trades,
--       DROP COLUMN show_paid, DROP COLUMN max_viewers;
