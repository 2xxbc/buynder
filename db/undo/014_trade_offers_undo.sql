-- Undo for 014_trade_offers.sql: removes the two offer tables (items first). Open offers are lost; cards that already moved stay where they are,
-- and the trade records written when offers were accepted stay in both people's Trades lists. Run it by hand after taking a backup.
-- This file is NOT in db/migrations on purpose, so the normal database script never runs it by accident.
DROP TABLE IF EXISTS trade_offer_items;
DROP TABLE IF EXISTS trade_offers;
