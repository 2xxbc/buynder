-- Undo for 020_shared_limits.sql. Back up first. The site keeps working: the limits go back to being counted per worker, in memory.
DROP TABLE rate_counters;
