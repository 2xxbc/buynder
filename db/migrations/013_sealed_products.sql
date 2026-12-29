-- 013_sealed_products.sql: sealed products (booster boxes, ETBs, bundles, tins...), kept apart from cards.
-- Run it with the database script in db/ (it backs up first). Nothing existing is changed.
-- The site and the nightly sweeps keep working before it runs: the sealed code checks that these tables exist.
--
--   sealed_products       one row per product: names, picture, latest prices (like market_cards, but for boxes)
--   sealed_price_history  one row per product per day, for the price chart
--   sealed_holdings       what a person owns (quantity, price paid), separate from the card collection
-- tcgplayer_id is the shared key: both PokeTrace and TCGCSV know it, so either source can fill or refresh a product.
CREATE TABLE sealed_products (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    tcgplayer_id  INT NOT NULL,
    poketrace_id  CHAR(36) NULL,
    name          VARCHAR(255) NOT NULL,
    set_slug      VARCHAR(100) NULL,
    set_name      VARCHAR(150) NULL,
    family        VARCHAR(40) NOT NULL DEFAULT 'other',
    image_url     VARCHAR(500) NULL,
    price         DECIMAL(10,2) NULL,
    avg7d         DECIMAL(10,2) NULL,
    avg30d        DECIMAL(10,2) NULL,
    sale_count    INT NOT NULL DEFAULT 0,
    price_source  VARCHAR(20) NULL,
    last_synced   DATETIME NULL,
    UNIQUE KEY uq_sealed_tcg (tcgplayer_id),
    UNIQUE KEY uq_sealed_poke (poketrace_id),
    INDEX idx_sealed_set (set_slug),
    INDEX idx_sealed_name (name)
);

CREATE TABLE sealed_price_history (
    sealed_id  INT NOT NULL,
    day        DATE NOT NULL,
    price      DECIMAL(10,2) NOT NULL,
    source     VARCHAR(20) NULL,
    PRIMARY KEY (sealed_id, day),
    CONSTRAINT fk_sealed_hist FOREIGN KEY (sealed_id) REFERENCES sealed_products (id) ON DELETE CASCADE
);

CREATE TABLE sealed_holdings (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    sealed_id   INT NOT NULL,
    quantity    INT NOT NULL DEFAULT 1,
    price_paid  DECIMAL(10,2) NULL,
    date_added  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_holdings_user (user_id),
    CONSTRAINT fk_holdings_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_holdings_sealed FOREIGN KEY (sealed_id) REFERENCES sealed_products (id) ON DELETE CASCADE
);

-- Undo (in this order):
--   DROP TABLE sealed_holdings; DROP TABLE sealed_price_history; DROP TABLE sealed_products;
