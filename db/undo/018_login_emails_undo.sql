-- Undo for 018_login_emails.sql. Back up first. The site keeps working: the code notices the tables are gone and switches the extras off.
DROP TABLE account_mail_log;
DROP TABLE known_devices;
DROP TABLE email_confirmations;
ALTER TABLE users DROP COLUMN email_confirmed_at;
