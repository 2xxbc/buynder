#!/bin/bash
# Nightly MySQL backup — keeps last 14 days
umask 077                      # the backup files are readable by their owner only
BACKUP_DIR="/path/to/buynder/backups"
DATE=$(date +%Y-%m-%d)
source /path/to/buynder/.env 2>/dev/null

# MYSQL_PWD, not -p: other accounts on the computer can read command lines
MYSQL_PWD="$DB_PASSWORD" mysqldump --no-tablespaces -u "$DB_USER" pokemarket 2>/dev/null | gzip > "$BACKUP_DIR/pokemarket-$DATE.sql.gz"

# Delete backups older than 14 days
find "$BACKUP_DIR" -name "pokemarket-*.sql.gz" -mtime +14 -delete

echo "$(date): backup done — $(ls -lh $BACKUP_DIR/pokemarket-$DATE.sql.gz 2>/dev/null | awk '{print $5}')"
