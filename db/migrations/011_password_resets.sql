-- 011_password_resets.sql: single-use password reset links. Run it with the database script in db/ (it backs up first).
-- The site keeps working before it runs: the reset routes answer "not available yet" until this table exists.
--
-- Only a SHA-256 hash of the secret in the emailed link is stored, never the link's secret itself, so a copy of the
-- database cannot be used to reset anyone's password. A link works once (used_at is set) and for 45 minutes
-- (expires_at). Asking for a new link retires the older ones. Old rows are harmless; they are removed when the
-- account is deleted (ON DELETE CASCADE) and can be pruned any time with the DELETE at the bottom.
CREATE TABLE password_resets (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    token_hash  CHAR(64) NOT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at  DATETIME NOT NULL,
    used_at     DATETIME NULL,
    UNIQUE KEY uq_reset_token (token_hash),
    INDEX idx_reset_user (user_id),
    CONSTRAINT fk_reset_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Prune (optional, any time):
--   DELETE FROM password_resets WHERE expires_at < NOW() - INTERVAL 7 DAY;
-- Undo:
--   DROP TABLE password_resets;
