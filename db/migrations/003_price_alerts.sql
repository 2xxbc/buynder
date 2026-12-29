-- 003_price_alerts.sql: price alerts with one daily digest per user, delivered by Discord DM and/or email.
-- Run with db/migrate.sh (it backs up first). No restart needed: the API checks for these tables on each request.
-- Needs migration 001 (product_condition_prices) to be useful: alerts only use honest prices from that table.
--
-- A new set of tables; the old `alerts` table is left alone (its columns aren't in the repo).

-- 1. The rules. One row per rule, owned by one user, on one of that user's saved cards.
CREATE TABLE price_alerts (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    user_id            INT NOT NULL,                     -- users.id: only this user can see or change it
    product_id         INT NOT NULL,                     -- products.id: a card this user saved (watchlist or collection)
    rule               VARCHAR(10) NOT NULL,             -- drop_pct, rise_pct, below, above
    value              DECIMAL(10,2) NOT NULL,           -- the % for drop_pct/rise_pct, the $ line for below/above
    min_change         DECIMAL(10,2) NULL,               -- % rules only: also needs a move of at least this many $
    base_price         DECIMAL(10,2) NULL,               -- % rules: the price the % is measured from (reset after each alert)
    last_price         DECIMAL(10,2) NULL,               -- the honest price at the last check (below/above fire on crossing)
    last_checked_at    DATETIME NULL,
    last_triggered_at  DATETIME NULL,
    last_trigger_price DECIMAL(10,2) NULL,
    active             TINYINT(1) NOT NULL DEFAULT 1,    -- 0 = paused by the user
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_price_alerts_user (user_id),
    INDEX idx_price_alerts_active (active, product_id)
);

-- 2. How each user wants alerts. No row = the defaults (delivery 'both', all changes, no minimum).
CREATE TABLE alert_settings (
    user_id           INT PRIMARY KEY,                   -- users.id
    delivery          VARCHAR(8) NOT NULL DEFAULT 'both',  -- email, discord, both, off
    email_kind        VARCHAR(6) NOT NULL DEFAULT 'both',  -- email digests: drops, rises or both
    email_min_pct     DECIMAL(5,2) NOT NULL DEFAULT 0,     -- email digests: leave out moves smaller than this %
    unsubscribe_token CHAR(43) NOT NULL,                  -- the one-click unsubscribe link in every email
    dm_problem        VARCHAR(20) NULL,                   -- e.g. dms_closed: shown as a banner on the site
    dm_problem_at     DATETIME NULL,
    updated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_alert_settings_token (unsubscribe_token)
);

-- 3. A linked Discord account. Only the Discord user ID and username: no tokens are stored.
CREATE TABLE discord_links (
    user_id          INT PRIMARY KEY,                    -- users.id (one Discord account per Buynder account)
    discord_id       VARCHAR(20) NOT NULL,               -- Discord's numeric user ID ("snowflake")
    discord_username VARCHAR(40) NOT NULL,
    linked_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_discord_links_discord (discord_id)     -- and one Buynder account per Discord account
);

-- 4. The digests waiting to go out. The unique key makes "ONE digest per user per day" a database rule.
CREATE TABLE alert_outbox (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    channel     VARCHAR(8) NOT NULL,                     -- discord or email
    digest_date DATE NOT NULL,
    body        TEXT NOT NULL,                           -- the digest as JSON: [{card, set, old, new, pct, rule, url}, ...]
    status      VARCHAR(8) NOT NULL DEFAULT 'queued',    -- queued, sent, failed
    attempts    INT NOT NULL DEFAULT 0,
    last_error  VARCHAR(120) NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at     DATETIME NULL,
    UNIQUE KEY uq_alert_outbox_daily (user_id, channel, digest_date),
    INDEX idx_alert_outbox_status (status, channel)
);

-- Check:  SHOW TABLES LIKE '%alert%';  SHOW TABLES LIKE 'discord_links';
-- Undo:   DROP TABLE alert_outbox; DROP TABLE discord_links; DROP TABLE alert_settings; DROP TABLE price_alerts;
