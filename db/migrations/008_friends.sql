-- 008_friends.sql: invite links and friends. Run it with the migrate script in db/ (it backs up first). Undo at the bottom.
-- Every table points at users with ON DELETE CASCADE, so "Delete my account" removes a person's invite links,
-- friendships and sharing choices with the account itself (no change to the delete code is needed).
--
-- invite_links: a personal link /invite/<token>. It expires, can be turned off (revoked_at) and has a use limit.
-- friendships: one row per pair, user_low < user_high so a pair can't be stored twice. invite_id says which link
--   brought them together (kept as NULL if that link is later deleted).
-- friend_sharing: what each person lets their friends see. Both default to OFF (0): connecting never shares by itself.
CREATE TABLE invite_links (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    owner_id   INT         NOT NULL,
    token      CHAR(32)    NOT NULL,
    created_at DATETIME    NOT NULL,
    expires_at DATETIME    NOT NULL,
    revoked_at DATETIME    NULL,
    uses       INT         NOT NULL DEFAULT 0,
    max_uses   INT         NOT NULL DEFAULT 5,
    UNIQUE KEY uq_invite_token (token),
    KEY idx_invite_owner (owner_id),
    CONSTRAINT fk_invite_owner FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE friendships (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    user_low   INT      NOT NULL,
    user_high  INT      NOT NULL,
    invite_id  INT      NULL,
    created_at DATETIME NOT NULL,
    UNIQUE KEY uq_friend_pair (user_low, user_high),
    KEY idx_friend_high (user_high),
    CONSTRAINT ck_friend_order CHECK (user_low < user_high),
    CONSTRAINT fk_friend_low  FOREIGN KEY (user_low)  REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_friend_high FOREIGN KEY (user_high) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_friend_invite FOREIGN KEY (invite_id) REFERENCES invite_links (id) ON DELETE SET NULL
);

CREATE TABLE friend_sharing (
    user_id          INT        NOT NULL PRIMARY KEY,
    share_collection TINYINT(1) NOT NULL DEFAULT 0,
    share_watchlist  TINYINT(1) NOT NULL DEFAULT 0,
    CONSTRAINT fk_sharing_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- Undo (the Friends page shows an empty state by itself while the tables are missing):
--   DROP TABLE friend_sharing; DROP TABLE friendships; DROP TABLE invite_links;
