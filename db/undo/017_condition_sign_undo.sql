-- Undo for 017_condition_sign.sql. Cards that were picked as plus or minus become plain Lightly played again (the card_condition column never changed).
-- Run it only after you have a backup. The app falls back to the plain behaviour by itself.
ALTER TABLE collection DROP COLUMN condition_sign;
ALTER TABLE trade_offer_items DROP COLUMN condition_sign;
DROP TABLE product_lp_sign_prices;
