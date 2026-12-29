#!/bin/bash
# Dry run of deploy/buynder-api-hardening.conf: runs a short check under exactly those limits, without touching the
# running website. Run it from the folder of the repo:  sudo bash deploy/try-api-hardening.sh
# Every line must say ok before the drop-in is installed.
CONF="$(dirname "$(readlink -f "$0")")/buynder-api-hardening.conf"
APP=/path/to/buynder

# folders systemd needs to exist before it can leave them writable
install -d -o youruser -g youruser "$APP/cache" "$APP/data" /home/youruser/.gunicorn
install -d -o youruser -g youruser -m 700 /home/youruser/buynder-ml/scan-photos
[ -e "$APP/grade.log" ] || install -o youruser -g youruser -m 600 /dev/null "$APP/grade.log"

args=()
while IFS= read -r line; do args+=(-p "$line"); done < <(grep -E '^[A-Za-z]+=' "$CONF")

systemd-run --wait --pipe --quiet --collect -p User=youruser -p WorkingDirectory="$APP" "${args[@]}" /bin/bash -c '
bad=0
say() { if eval "$2" >/dev/null 2>&1; then echo "ok    $1"; else echo "FAIL  $1"; bad=1; fi; }
for d in cache data /home/youruser/buynder-ml/scan-photos /home/youruser/.gunicorn /tmp; do
  say "can write in $d" "f=\$(mktemp -p $d) && rm \$f"
done
say "can add to grade.log" "test -w grade.log && : >> grade.log"
say "cannot change the code" "! test -w app.py && ! touch app.py"
say "cannot read SSH keys" "! ls /home/youruser/.ssh"
say "cannot read the backups" "! ls backups"
say "Python and its libraries load" "venv/bin/python -c \"import flask, mysql.connector, PIL, pytesseract, host_addresses; assert host_addresses.own_interfaces()\""
say "the text reader runs" "tesseract --version"
exit $bad'
