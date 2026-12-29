-- 014_trade_offers.sql: trade offers between friends (feature/friend-trades). Purely additive: two new tables, nothing existing is changed.
-- Run it with the database script in db/ (it backs up first). Undo: db/undo/014_trade_offers_undo.sql (drops these two tables; cards that already moved stay where they are).
-- The site keeps working before it runs: friend_trades.py checks that these tables exist and the Trades page then hides "With a friend".
--
--   trade_offers        one offer from one person to a friend: open until the friend accepts or declines, or the sender cancels
--   trade_offer_items   the cards on each side. side 'from' = what the sender gives, 'to' = what the friend gives.
--                       collection_id is the exact copy (blank for a friend's private card: the friend picks the copy when accepting).
-- Nothing here stores anyone's price paid.
CREATE TABLE trade_offers (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    from_user     INT          NOT NULL,
    to_user       INT          NOT NULL,
    status        VARCHAR(12)  NOT NULL DEFAULT 'open',   -- open, accepted, declined, cancelled, closed (no longer friends)
    cash_amount   DECIMAL(10,2) NOT NULL DEFAULT 0,
    cash_direction VARCHAR(10) NOT NULL DEFAULT 'none',   -- from the SENDER's side: paid (sender pays), received (sender gets), none
    notes         VARCHAR(500) NULL,
    created_at    DATETIME     NOT NULL,
    resolved_at   DATETIME     NULL,
    KEY idx_offer_to (to_user, status),
    KEY idx_offer_from (from_user, status),
    CONSTRAINT fk_offer_from FOREIGN KEY (from_user) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_offer_to   FOREIGN KEY (to_user)   REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE trade_offer_items (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    offer_id       INT          NOT NULL,
    side           VARCHAR(4)   NOT NULL,                 -- from or to
    collection_id  INT          NULL,
    product_id     INT          NULL,
    poketrace_id   VARCHAR(64)  NULL,
    card_name      VARCHAR(255) NOT NULL,
    set_name       VARCHAR(255) NULL,
    image_url      TEXT         NULL,
    card_condition VARCHAR(20)  NULL,
    quantity       INT          NOT NULL DEFAULT 1,
    agreed_value   DECIMAL(10,2) NULL,
    KEY idx_item_offer (offer_id),
    KEY idx_item_collection (collection_id),
    CONSTRAINT fk_item_offer FOREIGN KEY (offer_id) REFERENCES trade_offers (id) ON DELETE CASCADE
);
