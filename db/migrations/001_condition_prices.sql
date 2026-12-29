-- 001_condition_prices.sql: an honest price for each condition of each saved card, so Collection, Portfolio,
-- P&L and shared collections value a Lightly Played card at the Lightly Played price (Near Mint as the fallback).
-- Run with db/migrate.sh (it backs up first). Safe to run once; undo is at the bottom.
--
-- "Honest" uses the same rules as the card page (price_rules.py): a price only counts when the condition
-- had a real sale in the last 30 days. TCGplayer keeps re-publishing its last price every day even with no
-- sales, and that number is never stored here as a price (price stays NULL, status 'none').
--
-- Filled by:
--   /save-card-poketrace   Near Mint, from the history it already fetches (0 extra PokeTrace requests);
--                          all 5 conditions when the card page fetched them in the last 6 hours
--   update_prices.py (5 AM) Near Mint for every saved card, plus each condition someone actually owns
--
-- The app reads a row only if it was checked in the last 3 days; an older check counts as "not checked".
-- Until this migration runs, the app keeps valuing cards exactly as before (latest Near Mint price).
CREATE TABLE product_condition_prices (
    product_id     INT           NOT NULL,                 -- products.id
    card_condition VARCHAR(20)   NOT NULL,                 -- NEAR_MINT, LIGHTLY_PLAYED, MODERATELY_PLAYED, HEAVILY_PLAYED, DAMAGED
    price          DECIMAL(10,2) NULL,                     -- NULL = no sale in the last 30 days (never a carried-forward number)
    source         VARCHAR(20)   NULL,                     -- the site behind the price: TCGplayer or eBay
    status         VARCHAR(8)    NULL,                     -- ok (10+ sales in 30 days), low (1-9), none (0)
    sales_30d      INT           NULL,                     -- sales behind the price in the last 30 days
    last_sale_date DATE          NULL,                     -- most recent real sale of this condition, any site
    checked_at     DATETIME      NOT NULL,                 -- when we last looked
    PRIMARY KEY (product_id, card_condition)               -- one row per card and condition; a re-check replaces it
);

-- Check it worked:
--   SHOW CREATE TABLE product_condition_prices;
--
-- Undo (only if you need to go back; the app falls back to the old valuation by itself):
--   DROP TABLE product_condition_prices;
