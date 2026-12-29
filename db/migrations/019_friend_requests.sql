-- 019_friend_requests.sql: friend requests by username, and Block. Run it with the database script in db/ (it backs up
-- first). ADDITIVE ONLY: three new tables, nothing existing is changed. Safe to run twice.
-- The site works exactly as before until it runs: the "Add by username" box stays hidden.
-- Undo: db/undo/019_friend_requests_undo.sql
-- Every table points at users with ON DELETE CASCADE, so "Delete my account" removes a person's requests and blocks.

-- One row per direction. state: open (waiting), declined ("No thanks"), cancelled (the sender took it back).
-- A declined or cancelled row stays so that declined_at can keep the 30-day wait; a friendship deletes both rows.
CREATE TABLE IF NOT EXISTS friend_requests (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    from_user   INT         NOT NULL,
    to_user     INT         NOT NULL,
    state       VARCHAR(10) NOT NULL,
    created_at  DATETIME    NOT NULL,
    declined_at DATETIME    NULL,
    UNIQUE KEY uq_request_pair (from_user, to_user),
    KEY idx_request_to (to_user, state),
    CONSTRAINT fk_request_from FOREIGN KEY (from_user) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_request_to   FOREIGN KEY (to_user)   REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS friend_blocks (
    blocker_id INT      NOT NULL,
    blocked_id INT      NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (blocker_id, blocked_id),
    KEY idx_block_blocked (blocked_id),
    CONSTRAINT fk_blocker FOREIGN KEY (blocker_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_blocked FOREIGN KEY (blocked_id) REFERENCES users (id) ON DELETE CASCADE
);

-- When someone pressed Send, only to keep the limits (10 an hour, 30 a day). Rows older than a day are removed.
CREATE TABLE IF NOT EXISTS friend_request_sends (
    id      INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT      NOT NULL,
    sent_at DATETIME NOT NULL,
    KEY idx_send_user (user_id, sent_at),
    CONSTRAINT fk_send_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
