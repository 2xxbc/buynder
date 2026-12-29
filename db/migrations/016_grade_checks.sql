-- 016_grade_checks.sql: "My grade checks" (feature/psa-tracker). Purely additive: one new table, nothing existing is changed.
-- Run it with the database script in db/ (it backs up first). Undo: db/undo/016_grade_checks_undo.sql (drops the table).
-- (014 and 015 are taken by the friend trades and trade-day changes.)
-- The site keeps working before it runs: grade_tracker.py checks that the table exists and the page then hides the "Save this check" button and the saved list.
--
-- One row = one grade check the person CHOSE to save, as NUMBERS ONLY: our grade and range, the four sub-scores, the card's name, the date and the version of
-- our grading code. Later the person can add the real grade that came back and the grading company. NEVER a photo, a close-up or any picture data.
CREATE TABLE grade_checks (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    user_id       INT          NOT NULL,
    card_name     VARCHAR(120) NOT NULL,
    set_name      VARCHAR(120) NULL,
    checked_on    DATE         NOT NULL,                 -- the person's own calendar day (sent by the page)
    our_grade     TINYINT      NOT NULL,                 -- 1 to 10
    range_low     TINYINT      NOT NULL,
    range_high    TINYINT      NOT NULL,
    confidence    VARCHAR(8)   NOT NULL,                 -- low, medium, high
    centering     TINYINT      NULL,                     -- the four sub-scores (NULL = could not be checked)
    corners       TINYINT      NULL,
    edges         TINYINT      NULL,
    surface       TINYINT      NULL,
    code_version  VARCHAR(24)  NOT NULL,                 -- grade_combine.GRADING_VERSION when it was saved
    real_company  VARCHAR(12)  NULL,                     -- PSA, BGS, CGC, TAG, ACE, SGC or OTHER; companies are never mixed in the summary
    real_grade    DECIMAL(3,1) NULL,                     -- half grades possible (9.5)
    real_on       DATE         NULL,                     -- the day the person entered it
    created_at    DATETIME     NOT NULL,
    updated_at    DATETIME     NOT NULL,
    KEY idx_gc_user (user_id, checked_on),
    CONSTRAINT fk_gc_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;   -- the same engine and character set as every table in db/schema.sql
