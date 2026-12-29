-- 018_login_emails.sql: "email confirmed" state, the emailed confirm links, remembered devices, and a small log of account emails.
-- Run it with the database script in db/ (it backs up first). ADDITIVE ONLY: nothing is changed or removed.
-- The site works exactly as before until it runs: no confirm email, no new-device email, nothing extra in Settings.
-- Undo: db/undo/018_login_emails_undo.sql
--
-- Safe by design: only SHA-256 hashes of random secrets are stored (the confirm link's secret, the device cookie's
-- secret), never the secrets themselves, and no IP address or location is stored anywhere here.

-- 1. When the person confirmed their email address (NULL = not confirmed; every existing account starts that way).
ALTER TABLE users ADD COLUMN email_confirmed_at DATETIME NULL;

-- 2. The emailed "confirm my email" links: valid 3 days, usable once (used_at is set by the Confirm button).
CREATE TABLE email_confirmations (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    token_hash  CHAR(64) NOT NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at  DATETIME NOT NULL,
    used_at     DATETIME NULL,
    UNIQUE KEY uq_confirm_token (token_hash),
    INDEX idx_confirm_user (user_id),
    CONSTRAINT fk_confirm_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- 3. Devices an account has logged in from: a long random cookie marks a browser; only its hash is kept.
CREATE TABLE known_devices (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    device_hash CHAR(64) NOT NULL,
    first_seen  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_device (user_id, device_hash),
    INDEX idx_device_seen (user_id, last_seen),
    CONSTRAINT fk_device_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- 4. Which account emails were sent and when, only to keep the limits (3 "send again" per hour, 3 "new login" per day).
CREATE TABLE account_mail_log (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    kind        VARCHAR(20) NOT NULL,
    sent_at     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_mail_user_kind (user_id, kind, sent_at),
    CONSTRAINT fk_mail_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Prune (optional, any time):
--   DELETE FROM account_mail_log WHERE sent_at < NOW() - INTERVAL 7 DAY;
--   DELETE FROM email_confirmations WHERE expires_at < NOW() - INTERVAL 7 DAY;
