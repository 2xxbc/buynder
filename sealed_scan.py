"""Scanner side of sealed products: turn the picture service's box look-alikes into product rows, with the box-text
tie-break. The service says "sealed" only when the photo looks more like a box than like any card.

answer(ml, image, connect) -> {"sealed": {"matches": [...], "best": id or None, "how": "image"}} or None
Each match: {id, tcgplayer_id, name, kind, price, image_url, low_data, score}. Nothing here writes to the database."""
import re
import subprocess
import tempfile

import sealed_text

SHOW = 5
CLEAR_GAP = 0.04          # the best box must beat the runner-up by this to be called "best"
CLEAR_MIN = 0.55


def read_text(image):
    """Words printed on the box (tesseract, sparse text); '' when it fails or is not installed."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
            im = image.copy()
            im.thumbnail((1400, 1400))
            im.convert("RGB").save(f.name, quality=90)
            return subprocess.run(["tesseract", f.name, "stdout", "--psm", "11"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return ""


def rows_for(connect, ids):
    ids = [i for i in ids if str(i).isdigit()][:20]
    if not ids or connect is None:
        return {}
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id, tcgplayer_id, name, family, image_url, price, sale_count FROM sealed_products WHERE tcgplayer_id IN ("
                    + ", ".join(["%s"] * len(ids)) + ")", [int(i) for i in ids])
        return {str(r["tcgplayer_id"]): r for r in cur.fetchall()}
    except Exception:                                   # tables not there yet (migration 013): no sealed answer, cards as before
        return {}
    finally:
        conn.close()


def answer(ml, image, connect, text=None):
    cands = [(c["tcgplayer_id"], c["similarity"]) for c in (ml or {}).get("sealed") or []]
    if not cands:
        return None
    rows = rows_for(connect, [c for c, _ in cands])
    cands = [(c, s) for c, s in cands if c in rows]
    if not cands:
        return None
    text = read_text(image) if text is None else text
    ranked = sealed_text.rerank(cands, text, {c: rows[c]["name"] for c, _ in cands})[:SHOW]
    sims = dict(cands)
    out = []
    for c, s in ranked:
        r = rows[c]
        out.append({"id": r["id"], "tcgplayer_id": str(c), "name": r["name"], "kind": r["family"], "image_url": r["image_url"],
                    "price": float(r["price"]) if r["price"] is not None else None, "low_data": (r["sale_count"] or 0) < 10,
                    "score": round(min(1.0, s), 4)})
    best = None
    if len(ranked) and sims[ranked[0][0]] >= CLEAR_MIN and (len(ranked) < 2 or sims[ranked[0][0]] - sims[ranked[1][0]] >= CLEAR_GAP):
        best = out[0]["id"]
    return {"sealed": {"matches": out, "best": best, "how": "image"}}
