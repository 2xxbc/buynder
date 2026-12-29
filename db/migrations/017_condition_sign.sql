-- 017_condition_sign.sql: LP+ and LP- picked by hand (feature/lp-plus-minus-pick). Purely additive: two new empty columns and one new table.
-- Run it with the database script in db/ (it backs up first). Undo: db/undo/017_condition_sign_undo.sql.
-- The site keeps working before it runs: the code checks for these columns and the table, and until they exist the pickers show only the five
-- normal conditions and nothing else changes.
--
-- A sign is NOT a new condition. card_condition stays LIGHTLY_PLAYED; condition_sign says '+' or '-' (NULL = plain). Old code and old rows see plain LP.
ALTER TABLE collection ADD COLUMN condition_sign CHAR(1) NULL AFTER card_condition;
ALTER TABLE trade_offer_items ADD COLUMN condition_sign CHAR(1) NULL AFTER card_condition;

-- The price of "Lightly played plus/minus" for the cards someone owns with a sign, made by the 5 AM job from the last 5 sales on each side
-- (see price_rules.lp_sign_price). One row per card and sign; a re-check replaces it. status: ok, low (fewer than 5 sales on a side), fallback
-- (the plain Lightly played price is shown instead, reason says why: not_loaded, no_sales, wrong_order).
CREATE TABLE product_lp_sign_prices (
    product_id   INT           NOT NULL,                 -- products.id
    sign         CHAR(1)       NOT NULL,                 -- '+' or '-'
    price        DECIMAL(10,2) NULL,                     -- NULL when it fell back and plain Lightly played has no price either
    status       VARCHAR(8)    NOT NULL,
    reason       VARCHAR(12)   NULL,
    source       VARCHAR(20)   NULL,                     -- TCGplayer, eBay or "all sites"
    upper_avg    DECIMAL(10,2) NULL,                     -- average of the last sales of the better condition (Near mint for +, Lightly played for -)
    upper_sales  TINYINT       NOT NULL DEFAULT 0,
    lower_avg    DECIMAL(10,2) NULL,                     -- ... of the worse condition (Lightly played for +, Moderately played for -)
    lower_sales  TINYINT       NOT NULL DEFAULT 0,
    grouped      TINYINT       NOT NULL DEFAULT 0,       -- 1 = some days with several sales were valued at the middle of that day's low and high
    checked_at   DATETIME      NOT NULL,
    PRIMARY KEY (product_id, sign)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Check it worked:
--   SHOW COLUMNS FROM collection LIKE 'condition_sign';   SHOW CREATE TABLE product_lp_sign_prices;
