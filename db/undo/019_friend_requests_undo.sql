-- Undo for 019_friend_requests.sql. Back up first. The site keeps working: the code notices the tables are gone and
-- hides the username box again. Friendships already made stay.
DROP TABLE IF EXISTS friend_request_sends;
DROP TABLE IF EXISTS friend_blocks;
DROP TABLE IF EXISTS friend_requests;
