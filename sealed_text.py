"""Box-text tie-break for the sealed scanner: the words printed on the box (read by tesseract) against each candidate's
product name. No libraries beyond the standard one, so the app and the ML venv can both use it.

score(text, name)  = share of the name's meaningful words that appear in the text (0..1; near-misses count: 'Radlance' ~ 'Radiance')
rerank(cands, text, names, weight) = candidates [(id, similarity)] sorted by similarity + weight * score"""
import difflib
import re

SKIP = {"the", "of", "and", "pokemon", "pokémon", "tcg", "trading", "card", "game", "cards", "sealed", "new", "with"}


def words(text):
    return [w for w in re.findall(r"[a-z0-9']+", (text or "").lower().replace("é", "e"))]


def meaningful(name):
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", name or "")          # "[Seel]" / "(Pack of 6)" are not printed on the front
    return [w for w in words(name) if w not in SKIP and len(w) >= 2]


def score(text, name):
    need = meaningful(name)
    if not need:
        return 0.0
    seen = set(words(text))
    hits = 0
    for w in need:
        if w in seen or (len(w) >= 5 and difflib.get_close_matches(w, seen, n=1, cutoff=0.8)):
            hits += 1
    return hits / len(need)


def rerank(cands, text, names, weight=0.10, window=0.04):
    """cands: [(id, similarity)] best first; names: id -> product name. Only candidates within `window` of the best
    similarity are re-ordered (a tie-break, never an override); the rest keep their place. Similarity is unchanged."""
    if not (text or "").strip() or not cands:
        return list(cands)
    top = cands[0][1]
    near = [(c, s) for c, s in cands if top - s <= window]
    rest = cands[len(near):]
    near.sort(key=lambda cs: -(cs[1] + weight * score(text, names.get(cs[0], ""))))
    return near + rest
