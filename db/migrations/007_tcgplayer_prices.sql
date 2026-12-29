-- 007_tcgplayer_prices.sql: TCGplayer Market prices from TCGCSV (https://tcgcsv.com), one row per product and printing.
-- Run with db/migrate.sh (it backs up first). Undo is at the bottom. The app works without it (no TCGplayer prices shown).
--
-- tcgplayer_prices: filled nightly by tcgcsv_sync.py (after 20:30 UTC, when TCGCSV has updated). TCGCSV has one price per
--   printing (Normal, Holofoil, Reverse Holofoil...) and NO per-condition prices.
-- market_cards.tcgplayer_id: TCGplayer's product id for the card. The 3 AM sweep stores PokeTrace's refs.tcgplayerId
--   (exact); tcgcsv_sync.py fills the rest by set + card number + name (tcgplayer_match says which: 'poketrace' or 'name').
-- market_cards.variant: PokeTrace's printing (Holofoil / Normal / ...), used to pick the matching TCGplayer printing.
CREATE TABLE tcgplayer_prices (
    tcg_product_id INT           NOT NULL,                 -- TCGplayer productId (same number in TCGCSV and PokeTrace refs)
    sub_type       VARCHAR(40)   NOT NULL,                 -- the printing: Normal, Holofoil, Reverse Holofoil, 1st Edition Holofoil...
    group_id       INT           NULL,                     -- TCGCSV set id
    low_price      DECIMAL(10,2) NULL,
    mid_price      DECIMAL(10,2) NULL,
    high_price     DECIMAL(10,2) NULL,
    market_price   DECIMAL(10,2) NULL,                     -- TCGplayer Market Price, the headline price
    direct_low     DECIMAL(10,2) NULL,
    price_date     DATE          NOT NULL,                 -- the TCGCSV update this came from (UTC date)
    fetched_at     DATETIME      NOT NULL,
    PRIMARY KEY (tcg_product_id, sub_type)
);

ALTER TABLE market_cards
    ADD COLUMN tcgplayer_id    INT         NULL,
    ADD COLUMN tcgplayer_match VARCHAR(10) NULL,
    ADD COLUMN variant         VARCHAR(40) NULL,
    ADD INDEX idx_tcgplayer_id (tcgplayer_id);

-- Check it worked:
--   SHOW CREATE TABLE tcgplayer_prices;   DESCRIBE market_cards;
--
-- Undo (the app falls back to PokeTrace prices by itself):
--   DROP TABLE tcgplayer_prices;
--   ALTER TABLE market_cards DROP INDEX idx_tcgplayer_id, DROP COLUMN tcgplayer_id, DROP COLUMN tcgplayer_match, DROP COLUMN variant;
