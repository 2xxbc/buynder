#!/usr/bin/env python3
"""Turn the owner's saved scan photos + the card they chose into labelled training pairs. READ-ONLY and it does NOT train.

  venv/bin/python ml/export_scan_labels.py            # writes ~/buynder-ml/scan-photos/labels.json and prints a summary

A pair is (photo file, poketrace_id) where the owner added or watched that card from the scan (their own choice is the label;
if they picked our first suggestion, the scanner was right, if they picked another, that photo is a hard example).
Scans with no pick are skipped: nothing says which card it was. Retraining (ml/train_head.py) can read labels.json later;
that is a separate step the owner decides on.
"""
import json
import os
import sys

import mysql.connector
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))
import scan_history  # noqa: E402

conn = mysql.connector.connect(host=os.getenv("DB_HOST", "localhost"), user=os.getenv("DB_USER"),
                               password=os.getenv("DB_PASSWORD"), database=os.getenv("DB_NAME", "pokemarket"))
cur = conn.cursor()
cur.execute("SELECT id, picked_id, picked_action, top_matches FROM scan_log WHERE has_photo = 1 AND picked_id IS NOT NULL ORDER BY id")
pairs, hard = [], 0
for sid, picked, action, top in cur.fetchall():
    path = scan_history.photo_path(sid)
    if not path:
        continue
    first = (json.loads(top or "[]") or [[None]])[0][0]
    hard += picked != first
    pairs.append({"scan_id": sid, "photo": path, "poketrace_id": picked, "how_picked": action, "scanner_was_right": picked == first})
out = os.path.join(scan_history.PHOTO_DIR, "labels.json")
os.makedirs(scan_history.PHOTO_DIR, exist_ok=True)
with open(out, "w") as f:
    json.dump(pairs, f, indent=1)
print(f"{len(pairs)} labelled photos ({hard} where the owner picked something other than our first card) -> {out}")
conn.close()
