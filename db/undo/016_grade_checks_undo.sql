-- Undo for 016_grade_checks.sql: removes the saved grade checks table. Saved entries are lost. Run it by hand after taking a backup.
-- This file is NOT in db/migrations on purpose, so the normal database script never runs it by accident.
DROP TABLE IF EXISTS grade_checks;
