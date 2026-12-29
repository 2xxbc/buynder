-- 010_scan_log.sql: a history of scans (what the scanner read, what it picked, what the person then chose), so the
-- scanner can be tuned from real use. Run it with the migrate script in db/ (it backs up first). The API keeps
-- working before it runs: scan logging switches itself off quietly until the table exists.
--
-- One row per scan. Results only: the photo itself is saved to disk (outside the repo) for the owner's own account
-- only, never in this table. Rows older than 90 days are deleted by scripts/scan_cleanup.py (a daily cron line).
--   how            image (picture match), text (name read from the card), slab (graded-slab label read)
--   read_text      what the text reading found (NULL when it was thrown away as unreliable)
--   top_matches    JSON: up to 5 of [poketrace_id, score 0-100]
--   picked_*       the card the person added or watched from this scan (NULL = none yet / none)
CREATE TABLE scan_log (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    user_id          INT NOT NULL,
    created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    how              VARCHAR(8) NOT NULL,
    read_text        VARCHAR(200) NULL,
    slab_company     VARCHAR(8) NULL,
    slab_grade       VARCHAR(6) NULL,
    slab_cert        VARCHAR(20) NULL,
    top_matches      TEXT NULL,
    best_match       VARCHAR(64) NULL,
    confident        TINYINT(1) NOT NULL DEFAULT 0,
    took_ms          INT NULL,
    has_photo        TINYINT(1) NOT NULL DEFAULT 0,
    picked_id        VARCHAR(64) NULL,
    picked_action    VARCHAR(10) NULL,
    picked_at        DATETIME NULL,
    INDEX idx_scan_created (created_at),
    INDEX idx_scan_user (user_id, created_at),
    CONSTRAINT fk_scan_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Undo:
--   DROP TABLE scan_log;
