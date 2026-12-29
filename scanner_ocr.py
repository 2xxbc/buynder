"""Reading a card photo: a normal card (name along the top, number along the bottom) or a graded slab
(PSA / CGC / BGS label with the grade, card name, number and year/set words).

Pure helpers plus `scan_image(image, search)`; app.py's /scan-card does the login, rate limit and file checks and
calls this. Nothing here calls a network service (no PSA cert lookup: that needs the owner's token)."""
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytesseract
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

# The buynder-api service runs with PATH=<venv>/bin only, so a bare "tesseract" is not found there. Look it up
# on whatever PATH we have, then fall back to the standard Ubuntu location.
pytesseract.pytesseract.tesseract_cmd = shutil.which("tesseract") or "/usr/bin/tesseract"

os.environ.setdefault("OMP_THREAD_LIMIT", "1")   # one thread per tesseract run: we run several at once instead (faster overall)

OCR_ERRORS = (pytesseract.TesseractError, pytesseract.TesseractNotFoundError)

NOT_NAMES = {"stage", "basic", "trainer", "energy", "pokemon", "hp"}

COMPANIES = {"PSA": "PSA", "CGC": "CGC", "BGS": "BGS", "BECKETT": "BGS", "SGC": "SGC", "TAG": "TAG", "ACE": "ACE"}
# Words printed on a label besides the card's name; they are not part of it
LABEL_WORDS = {
    "GEM", "MT", "MINT", "NM", "NEAR", "EX", "EXC", "EXCELLENT", "VG", "GOOD", "FAIR", "POOR", "PRISTINE", "BLACK",
    "LABEL", "CERT", "CERTIFIED", "AUTHENTIC", "HOLO", "REVERSE", "FULL", "ART", "1ST", "EDITION", "FIRST", "UNLIMITED",
    "SHADOWLESS", "POKEMON", "TCG", "GAME", "CARD", "ENGLISH", "JAPANESE", "EN", "JP", "PSA", "CGC", "BGS", "SGC",
    "BECKETT", "TAG", "ACE", "SPECIAL", "ILLUSTRATION", "RARE", "SECRET", "PROMO",
}
GRADE_WORDS = r"(?:GEM\s*MT|GEM\s*MINT|PRISTINE|MINT\+?|NM[-\s]*MT\+?|NEAR\s*MINT[-\s]*MINT|NM|EX[-\s]*MT|EXC(?:ELLENT)?|VG|GOOD|FAIR|POOR)"


def _ocr(img, config="--psm 6"):
    """image_to_string that never raises: a photo tesseract can't read just gives no text (the image match can still work)."""
    try:
        return pytesseract.image_to_string(img, config=config)
    except pytesseract.TesseractError:
        return ""


def slab_info(text):
    """Look through OCR text for a grading label. Returns None when it doesn't look like a slab, else
    {company, grade (str like '10' or '9.5' or None), cert (str or None), year, number, name_words, set_words, sure}.
    `sure` is True only when both the company and a grade were read."""
    up = re.sub(r"[^A-Z0-9#./\-\s\n+]", " ", (text or "").upper())
    flat = re.sub(r"[ \t]+", " ", up)
    company = None
    for word, canon in COMPANIES.items():
        if re.search(rf"\b{word}\b", flat):
            company = canon
            break
    # a grade is the number right after the company or after the grade words: "PSA 10", "GEM MT 10", "MINT 9", "9.5"
    grade = None
    m = re.search(rf"{GRADE_WORDS}\s*[-:]?\s*(10|[1-9](?:\.5)?)\b", flat)
    if m:
        grade = m.group(1)
    if grade is None and company:
        m = re.search(rf"\b{company}\s*[-:]?\s*(10|[1-9](?:\.5)?)\b", flat)
        if m:
            grade = m.group(1)
    looks_like_label = bool(re.search(r"(?m)^\s*(19[89]\d|20[0-3]\d)\s+POKEMON\b", flat)) and bool(re.search(r"(?<![\d./])\d{8,9}(?![\d./])", flat))
    if looks_like_label and re.search(r"\bGEM\s*MT\b", flat):    # PSA's own words for a 10; its logo is a hologram, so "PSA" is often unreadable
        company = company or "PSA"
        grade = grade or "10"
    if company is None and grade is None and not looks_like_label:
        return None
    if company is None and grade is not None and not re.search(GRADE_WORDS, flat):
        return None
    cert = None
    m = re.search(r"(?<![\d./])(\d{8,9})(?![\d./])", flat.replace(" ", " "))
    if m:
        cert = m.group(1)
    year = None
    m = re.search(r"\b(19[89]\d|20[0-3]\d)\b", flat)
    if m:
        year = m.group(1)
    number = None
    m = re.search(r"#\s*(\d{1,3})\b", flat)
    if m:
        number = m.group(1)
    # PSA/CGC labels: line 1 starts with the year and holds the set ("2023 POKEMON PAL EN-PALDEA EVOLVED");
    # the next line starts with the card number and holds the name ("125 CHARIZARD EX-FULL ART").
    name_words, set_words = [], []
    for line in up.split("\n"):
        if re.search(GRADE_WORDS + r"\s*[-:]?\s*\d", line) or re.search(r"\b\d{8,9}\b", line):
            continue
        lead = re.match(r"\s*#?\s*(\d{1,3})\s+(?=[A-Z])", line)
        is_set_line = bool(re.match(r"\s*(19[89]\d|20[0-3]\d)\b", line))
        words = [w for w in re.sub(r"[^A-Z\s'-]", " ", line).replace("-", " ").split() if len(w) > 1 or w == "V"]
        keep = [w for w in words if w not in LABEL_WORDS]
        if not keep:
            continue
        if lead and not name_words:
            name_words = keep[:4]
            number = number or lead.group(1)
        elif is_set_line:
            set_words += keep
        elif not name_words and len(keep) <= 4:
            name_words = keep
        else:
            set_words += keep
    return {"company": company, "grade": grade, "cert": cert, "year": year, "number": number,
            "name_words": name_words, "set_words": set_words[-4:], "sure": bool(company and grade)}


def grade_key(info):
    """PokeTrace's key for the grade: PSA_10, CGC_9_5. None unless the company and grade were both read."""
    if info and info.get("sure"):
        return f"{info['company']}_{info['grade'].replace('.', '_')}"
    return None


def name_candidates(all_text):
    """Likely card names from the top strip of a normal card, best first."""
    out = []
    for line in all_text.split("\n"):
        cleaned = re.sub(r"[^a-zA-Z\s]", "", line).strip()
        if 3 <= len(cleaned) <= 25 and cleaned.lower() not in NOT_NAMES and len(cleaned.split()) <= 4:
            out.append(cleaned)
    return out


def read_number(image):
    """The collector number (like 173/167) printed along the bottom edge."""
    bottom = ImageEnhance.Contrast(ImageOps.grayscale(
        image.crop((0, int(image.height * 0.88), image.width, image.height)))).enhance(2.0)
    for psm in ("7", "6"):
        m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", _ocr(bottom, config=f"--psm {psm}"))
        if m:
            return f"{int(m.group(1))}/{int(m.group(2))}"
    return None


def search_first(search, queries):
    """Run the queries in order and return the first non-empty list of matches."""
    for q in queries:
        found = search(q)
        payload = found[0] if isinstance(found, tuple) else found
        matches = (payload or {}).get("results") or []
        if matches:
            return matches
    return []


def _scan_text(image, search, connect=None):
    """-> dict for the /scan-card answer. Never guesses a grade: `grade` is only set when the label was read."""
    image = ImageOps.exif_transpose(image).convert("RGB")      # phone photos carry their rotation in EXIF
    top = image.crop((0, 0, image.width, image.height // 4))
    if top.width > 1400:                                        # phone photos are 4000px wide: reading them smaller is faster and as good
        top = top.resize((1400, max(1, round(top.height * 1400 / top.width))))
    gray = ImageOps.grayscale(top)
    sharp = ImageEnhance.Contrast(gray).enhance(2.0).filter(ImageFilter.SHARPEN)
    threshold = sharp.point(lambda p: 255 if p > 130 else 0)

    def label_text():
        return "\n".join([_ocr(sharp, config="--psm 7"), _ocr(threshold, config="--psm 7"), _ocr(sharp, config="--psm 6")])

    # The label text, the name hunt and the number hunt do not depend on each other: run them side by side.
    use_vocab = bool(connect and load_vocabulary(connect))
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_text = pool.submit(label_text)
        f_name = pool.submit(read_name_from_photo, image) if use_vocab else None
        f_num = pool.submit(read_number_from_photo, image) if use_vocab else None
        all_text = f_text.result()
        photo_name = f_name.result() if f_name else (None, 0, False)
        photo_number = f_num.result() if f_num else None

    slab = slab_info(all_text)
    if slab:
        # A slab label is small in the photo: read its left (set, name) and right (grade) parts again, bigger
        w, h = top.size
        parts = []
        for box in ((0, 0, int(w * 0.68), h), (int(w * 0.6), 0, w, h)):
            part = ImageOps.grayscale(top.crop(box))
            part = ImageEnhance.Contrast(part).enhance(2.0).resize((part.width * 2, part.height * 2))
            parts.append(_ocr(part, config="--psm 6"))
        better = slab_info("\n".join(parts))
        if better and (better["sure"] or not slab["sure"]):
            slab = better
        name = " ".join(slab["name_words"]).title() if slab["name_words"] else None
        number = slab["number"]
        queries = []
        if name and number:
            queries.append(f"{name} {number}")
        if name and slab["set_words"]:
            queries.append(f"{name} {' '.join(slab['set_words'][:2]).lower()}")
        if name:
            queries.append(name)
        matches = search_first(search, queries) if queries else []
        return {"detected_name": name, "detected_number": number, "matches": matches[:6], "_rows": matches,
                "slab": {"company": slab["company"], "grade": slab["grade"], "grade_key": grade_key(slab),
                         "cert": slab["cert"], "year": slab["year"], "sure": slab["sure"]},
                **({} if name else {"error": "This looks like a graded slab, but I couldn't read the card's name from the label. "
                                             "Try a flatter, brighter photo of the label, or search by name instead."})}

    if use_vocab:
        name, _, strong = photo_name
        if name:
            number = photo_number
            matches = search_first(search, ([f"{name} {number}"] if number else []) + [name])
            if not matches and number:
                matches = search_first(search, [name])
            return {"detected_name": name, "detected_number": number, "matches": matches[:6], "_rows": matches,
                    "confident": strong}                          # False = a short, single-word reading: the person must check

    cands = name_candidates(all_text)
    card_name = next((c for c in cands if c[0].isupper()), cands[0] if cands else None)
    if not card_name:
        return {"error": "Could not read the card name. Try a flatter, brighter photo, or search by name instead."}
    number = read_number(image)
    matches = search_first(search, ([f"{card_name} {number}"] if number else []) + [card_name])
    return {"detected_name": card_name, "detected_number": number, "matches": matches[:6], "_rows": matches}


# ---------------------------------------------------------------- the local image-embedding service (optional)
import io as _io
import os as _os

ML_URL = _os.environ.get("BUYNDER_ML_URL", "http://127.0.0.1:5055")      # "off" disables it
ML_TIMEOUT = (1.0, 6.0)                                                  # connect, read: fall back fast when it is down
SHOW = 5


def ml_identify(image, slab=False, top=40):
    """Ask the local service (ml/service.py, separate venv) which cards the photo looks like.
    -> its JSON, or None when it is off, down or slow (the caller then uses the text-based scan)."""
    if not ML_URL or ML_URL == "off":
        return None
    try:
        import requests
        im = image.copy()
        im.thumbnail((1400, 1400))
        buf = _io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        r = requests.post(f"{ML_URL}/identify?top={int(top)}" + ("&slab=1" if slab else ""), data=buf.getvalue(), timeout=ML_TIMEOUT)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def _base_name(name):
    return re.sub(r"\s*[-(].*$", "", (name or "")).strip().lower()


# Printings that are rarely what a person holds: tournament decks, jumbo cards, mixed bins. They stay in the
# list but rank lower unless the text reading found them too.
ODD_SETS = ("world championship", "jumbo", "miscellaneous", "league & championship", "league and championship")
ODD_PENALTY = 0.06
FILLER_GAP = 0.10        # a card this much less similar than the best one is filler: shown only to keep 3 cards
MIN_SHOWN = 3
SAME_ART_GAP = 0.012     # two printings of one name scoring this close look the same: show one


UNSURE_GAP = 0.05        # "I'm not sure" only when a different card is this close to the top one
TIE_GAP = 0.03           # same-name printings scoring this close are told apart by colour (the RGB Mews)
COLOUR_WEIGHT = 0.05


def _hue_profile(img):
    """How much of the picture is red-, green- and blue-dominant (3 shares adding to 1), after gray-world white balance so a
    warm lamp does not turn everything red. None when the picture is nearly grey."""
    im = img.convert("RGB")
    im.thumbnail((96, 96))
    mean = ImageStat.Stat(im).mean
    grey = sum(mean) / 3
    k = [grey / max(m, 1) for m in mean]
    shares = [0, 0, 0]
    raw = im.tobytes()
    for i in range(0, len(raw), 3):
        v = [raw[i + j] * k[j] for j in range(3)]
        top = max(v)
        if top - min(v) >= 12:
            shares[v.index(top)] += 1
    total = sum(shares)
    return [x / total for x in shares] if total >= 30 else None


def _reference_image(pid):
    base = _os.environ.get("BUYNDER_ML_DIR") or _os.path.expanduser("~/buynder-ml")
    for source in ("poketrace", "tcgplayer"):
        f = _os.path.join(base, "cache", source, f"{pid}.img")
        if _os.path.exists(f):
            try:
                return Image.open(f)
            except Exception:
                pass
    return None


def _colour_tiebreak(scored, image):
    """Printings of one card that differ only by colour (Mew R/RGB, G/RGB, B/RGB) look alike to the picture model.
    When the top cards share a name and score nearly the same, let the photo's colours decide between them."""
    if image is None or len(scored) < 2:
        return scored
    top_name = _base_name(scored[0][2].get("name"))
    tied = [t for t in scored if t[0] >= scored[0][0] - TIE_GAP and _base_name(t[2].get("name")) == top_name]
    if len(tied) < 2:
        return scored
    try:
        w, h = image.size
        mine = _hue_profile(image.crop((int(w * 0.2), int(h * 0.22), int(w * 0.8), int(h * 0.8))))
        if not mine:
            return scored
        adjusted = {}
        for t in tied:
            ref = _reference_image(t[2].get("poketrace_id"))
            theirs = _hue_profile(ref) if ref is not None else None
            if theirs:
                adjusted[id(t)] = t[0] + COLOUR_WEIGHT * sum(min(a, b) for a, b in zip(mine, theirs))
        if len(adjusted) < len(tied):
            return scored
    except Exception:
        return scored
    return sorted(((adjusted.get(id(t), t[0]), t[1], t[2]) for t in scored), key=lambda t: -t[0])


def combine_with_ml(out, ml, lookup, text_rows, image=None):
    """Merge the service's look-alike list with the text reading: image similarity decides, the text adds a little.
    Always up to 5 cards; same-name printings of the top card are kept so the promo AND the regular one both show.
    'best_match' only when the image match clearly wins and the text doesn't disagree."""
    ids = [c["poketrace_id"] for c in ml.get("cards", [])]
    sims = {c["poketrace_id"]: c["similarity"] for c in ml.get("cards", [])}
    shown = {c["poketrace_id"]: c.get("score", c["similarity"]) for c in ml.get("cards", [])}   # what the page calls "% like your photo"
    rows = {r["poketrace_id"]: r for r in (lookup(ids) or [])} if lookup and ids else {}
    text_ids = {r.get("poketrace_id") for r in text_rows}
    detected = _base_name(out.get("detected_name"))
    scored = []
    for pid in ids:
        r = rows.get(pid)
        if not r:
            continue
        bonus = (0.05 if pid in text_ids else 0) + (0.03 if detected and detected in _base_name(r.get("name")) else 0)
        if pid not in text_ids and any(w in (r.get("set_name") or "").lower() for w in ODD_SETS):
            bonus -= ODD_PENALTY
        scored.append((sims[pid] + bonus, sims[pid], r))
    for r in text_rows:                                           # text-only candidates the service did not list
        if r.get("poketrace_id") not in sims and len(scored) < 30:
            scored.append((0.0, 0.0, r))
    scored.sort(key=lambda t: -t[0])
    if not scored:
        return out
    scored = _colour_tiebreak(scored, image)
    top = scored[0][2]
    top_name = _base_name(top.get("name"))
    chosen, taken = [], []                                            # taken: (name, set, number, similarity) of cards already shown

    def duplicate(t):
        """Same card listed twice: identical name+set+number, or (apart from the top card, whose variants we WANT to see)
        the same name with nearly the same picture score."""
        name, st, num = (t[2].get("name") or "").strip().lower(), t[2].get("set_name"), t[2].get("card_number") or t[2].get("number")
        return any(n == name and ((s2, c2) == (st, num) or (t[1] > 0 and _base_name(name) != top_name and abs(sim - t[1]) < SAME_ART_GAP)) for n, s2, c2, sim in taken)

    def take(t):
        chosen.append(t)
        taken.append(((t[2].get("name") or "").strip().lower(), t[2].get("set_name"), t[2].get("card_number") or t[2].get("number"), t[1]))

    for t in scored:                                                  # the top card's own printings first (promo AND regular)
        if len([c for c in chosen if _base_name(c[2].get("name")) == top_name]) >= 3:
            break
        if _base_name(t[2].get("name")) == top_name and t[1] > 0 and not duplicate(t):
            take(t)
    for t in scored:
        if len(chosen) >= SHOW:
            break
        if t in chosen or duplicate(t):
            continue
        if t[1] > 0 and len(chosen) >= MIN_SHOWN and t[0] < scored[0][0] - FILLER_GAP:
            continue                                                  # junk filler far below the best match
        take(t)
    chosen.sort(key=lambda t: -t[0])
    out["matches"] = [dict(t[2], match_score=round(max(0.0, shown.get(t[2].get("poketrace_id"), t[1])) * 100)) for t in chosen[:SHOW] if t[1] > 0] or out.get("matches", [])
    conflict = bool(detected) and out.get("confident", True) and detected not in _base_name(top.get("name"))
    out["best_match"] = ml.get("best") if ml.get("best") == top.get("poketrace_id") and not conflict else None
    out["how"] = "image"
    out.pop("error", None)
    shown_names = [_base_name(m.get("name")) for m in out["matches"][:3]]
    read = _base_name(out.get("detected_name"))
    if read and not any(read in n for n in shown_names):
        out["detected_name"] = None                               # reading that no top card agrees with: garbage, don't show it
    rivals = [t for t in chosen if _base_name(t[2].get("name")) != top_name and t[1] > 0]
    out["unsure"] = out["best_match"] is None and bool(rivals) and chosen[0][0] - rivals[0][0] < UNSURE_GAP
    return out


def scan_image(image, search, connect=None, lookup=None):
    """The whole scan. 1) the image-embedding service (if up) says which cards the photo looks like, or that it is too
    blurry; 2) the text reading (card name / slab label); 3) both are merged. Nothing is a guess shown as fact:
    'best_match' is set only when one card clearly wins; otherwise the person picks."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    with ThreadPoolExecutor(max_workers=2) as pool:                # the picture match and the text reading run side by side
        f_ml = pool.submit(ml_identify, image)
        f_text = pool.submit(_scan_text, image, search, connect)
        ml = f_ml.result()
        if ml and ml.get("blurry"):
            f_text.cancel()
            return {"error": "This photo is too blurry, please retake it (hold the card still and let the camera focus).", "blurry": True}
        out = f_text.result()
    rows = out.pop("_rows", [])
    slab = bool(out.get("slab"))
    if slab:
        ml = ml_identify(image, slab=True) or ml                  # the card window inside the slab, not the label
    if ml and ml.get("sealed"):                                   # the photo looks more like a box than like any card
        import sealed_scan
        box = sealed_scan.answer(ml, image, connect)
        if box:
            return box
    if ml and ml.get("cards"):
        return combine_with_ml(out, ml, lookup, rows, image)
    return out                                                    # service down or no answer: today's text-based scan


# ---------------------------------------------------------------- real phone photos (card held in a hand, busy background)
# The card is rarely the whole photo, so "the top quarter" is background. Instead read all the words in the photo
# with their positions, and keep only words that (nearly) match a real card name from our own table. A word counts
# only if it matches a known name word; ambiguity is left to the person (we show the matching cards, never pick one).
import difflib
import time as _time
from collections import defaultdict

GAME_WORDS = set("""pokemon pokémon energy attack attacks damage benched bench active your opponent opponents deck card cards prize prizes
ability evolves evolution stage basic trainer item supporter stadium tool special coin flip heads tails hand discard draw search turn
this that with from each does more for the and may put into onto weakness resistance retreat illustrator when you any one two
all their its not can use used until end next during after before choose then take shuffle whenever each other has have are was
base level legend""".split())
GENERIC_NAME_WORDS = {"mega", "ex", "gx", "vmax", "vstar", "radiant", "dark", "light", "shining", "team"}

_VOCAB = {"at": 0, "names": None, "words": None, "by_word": None}


def _norm_name(name):
    name = re.sub(r"\s*[-–]\s*\d+.*$", "", name or "")       # "Mega Zygarde ex - 071" -> "Mega Zygarde ex"
    name = re.sub(r"\s*\(\s*[^)]*\)\s*$", "", name)          # "Toxel (105)" -> "Toxel"
    return name.strip()


def set_vocabulary(card_names):
    """card_names: iterable of names from our market_cards table (cached by the caller / by load_vocabulary)."""
    names = {_norm_name(n) for n in card_names if n}
    by_word = defaultdict(set)
    for n in names:
        for w in re.findall(r"[A-Za-z']{2,}", n.lower()):
            by_word[w].add(n)
    _VOCAB.update(at=_time.time(), names=names, by_word=by_word, words=sorted(w for w in by_word if len(w) >= 3))
    return len(names)


def vocabulary_ready():
    return bool(_VOCAB["names"])


def _match_word(token):
    """The vocabulary word this OCR token is (nearly) equal to, or None."""
    t = re.sub(r"[^a-z']", "", token.lower())
    if len(t) < 3 or t in GAME_WORDS:
        return None
    if t in _VOCAB["by_word"]:
        return t
    if len(t) < 5:
        return None                                           # short words must match exactly
    close = difflib.get_close_matches(t, [w for w in _VOCAB["words"] if abs(len(w) - len(t)) <= 2], n=1, cutoff=0.8)
    return close[0] if close and close[0] not in GAME_WORDS else None


def _ocr_words(img):
    d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT)
    out = []
    for i, w in enumerate(d["text"]):
        w = w.strip()
        try:
            conf = float(d["conf"][i])
        except ValueError:
            conf = -1
        if w and conf >= 25 and len(w) >= 2:
            out.append({"t": w, "x": d["left"][i], "y": d["top"][i], "h": d["height"][i], "w": d["width"][i],
                        "line": (d["block_num"][i], d["par_num"][i], d["line_num"][i])})
    return out


# Where a card's name sits in a phone photo of a card held up to the camera (the in-app guide box asks for this):
# the upper part of the frame. Windows are (left, top, right, bottom) as fractions of the photo.
NAME_WINDOWS = [(0.06, 0.07, 0.94, 0.24), (0.06, 0.15, 0.94, 0.32), (0.06, 0.02, 0.94, 0.18), (0.06, 0.24, 0.94, 0.42)]


def _window_variants(base, box):
    w, h = base.size
    crop = base.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    scale = max(1.0, 1800 / crop.width)
    crop = crop.resize((int(crop.width * scale), int(crop.height * scale)))
    flat = ImageOps.autocontrast(crop, cutoff=2)
    yield flat
    yield ImageOps.invert(flat)                                   # light text on a dark header (Darkrai, Mewtwo ...)
    yield flat.point(lambda p: 255 if p > 150 else 0)             # glare-free dark text


def _lines_of(img):
    d = pytesseract.image_to_data(img, config="--psm 6", output_type=pytesseract.Output.DICT)
    lines = defaultdict(list)
    for i, w in enumerate(d["text"]):
        w = w.strip()
        try:
            conf = float(d["conf"][i])
        except ValueError:
            conf = -1
        if w and conf >= 20:
            lines[(d["block_num"][i], d["par_num"][i], d["line_num"][i])].append((d["left"][i], w))
    return [[w for _, w in sorted(items)] for items in lines.values()]


def read_name_from_photo(image):
    """-> (name or None, how many known names contain the words read). Uses the vocabulary from set_vocabulary."""
    im = image.copy()
    im.thumbnail((2000, 2000))
    base = ImageOps.grayscale(im)
    best = None
    started = _time.time()
    exact_words = {}
    for order, box in enumerate(NAME_WINDOWS):
        if best and (best[3] or _time.time() - started > NAME_BUDGET + 1):
            break                                                # a strong reading, or out of time budget
        for v in _window_variants(base, box):
            if best and _time.time() - started > NAME_BUDGET:
                break
            for tokens in _lines_of(v):
                ordered = []
                pieces = [p for tok in tokens for p in re.findall(r"[A-Za-z']+", tok)]
                # a card's name line also carries "BASIC" / "STAGE 1" / "Item" and often the "ex" logo
                cue = sum(1.5 for p in pieces if p.lower() in ("basic", "stage", "item", "supporter", "ex") or
                          (len(p) <= 6 and p.lower().endswith("x") and p.lower() != "x" and len(p) > 3))
                for tok in pieces:
                    m = _match_word(tok)
                    if m is None and len(tok) <= 5 and tok[-1:].lower() == "x":
                        m = _match_word(tok[:-1])                  # the "ex" logo read as one glued letter: "Mewx"
                    if m and m not in ordered:
                        ordered.append(m)
                        if tok.lower() == m:
                            exact_words.setdefault(m, set()).add(m)   # read exactly, not fuzzily
                core = [m for m in ordered if m not in GENERIC_NAME_WORDS]
                if not core:
                    continue
                contain = set.intersection(*[_VOCAB["by_word"][m] for m in ordered])
                if not contain:
                    ordered = core
                    contain = set.intersection(*[_VOCAB["by_word"][m] for m in core])
                if not contain:
                    continue
                score = len(ordered) * 2 + sum(len(m) for m in core) / 10 - min(len(contain), 50) / 50 - order * 0.15 + min(cue, 1.5)
                strong = len(ordered) >= 2 or (len(core[0]) >= 5 and core[0] in exact_words.get(core[0], ()))
                if best is None or score > best[0]:
                    best = (score, ordered, len(contain), strong)
    if not best:
        return None, 0, False
    words = best[1]
    exact = [n for n in _VOCAB["names"] if [w.lower() for w in re.findall(r"[A-Za-z']+", n)] == words]
    return (exact[0] if exact else " ".join(w.capitalize() for w in words)), best[2], best[3]


def scan_photo(image, card_names=None):
    """Bench helper and fallback: name from the whole photo, via the vocabulary."""
    if card_names is not None and not vocabulary_ready():
        set_vocabulary(card_names)
    name, n, strong = read_name_from_photo(image)
    return {"detected_name": name, "candidates": n, "confident": strong}


NAME_BUDGET = 2.5                 # seconds the name hunt may spend (it runs beside the picture match)
NUMBER_WINDOW = (0.05, 0.62, 0.95, 0.86)


def read_number_from_photo(image):
    """The collector number (173/167) printed low on the card, for a photo where the card is not the whole frame."""
    im = image.copy()
    im.thumbnail((2000, 2000))
    base = ImageOps.grayscale(im)
    for v in _window_variants(base, NUMBER_WINDOW):
        for tokens in _lines_of(v):
            m = re.search(r"(\d{1,3})\s*/\s*(\d{1,3})", " ".join(tokens))
            if m and int(m.group(2)) >= 10:
                return f"{int(m.group(1))}/{int(m.group(2))}"
    return None


def load_vocabulary(connect, max_age=6 * 3600):
    """Fill the name vocabulary from market_cards (read-only, cached for hours). Returns True when it is ready."""
    if vocabulary_ready() and _time.time() - _VOCAB["at"] < max_age:
        return True
    try:
        conn = connect()
        try:
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT name FROM market_cards WHERE name IS NOT NULL")
            set_vocabulary(r[0] for r in cur.fetchall())
        finally:
            conn.close()
    except Exception:
        pass                                                      # no database: the older reading still works
    return vocabulary_ready()
