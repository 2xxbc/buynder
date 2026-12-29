"""Grade check, scoring side (stdlib only, so the app and the tests can use it without numpy).
combine(front, back) turns the measurements the ML service took from two photos into an estimated grade, a range,
a confidence level, sub-scores with plain-words explanations and a raw condition guess.
It is an ESTIMATE from photos, not an official grade. Plan: docs/plans/grading.md."""
import math

DISCLAIMER = "Estimated grade, not an official grade. We are not affiliated with PSA."

# Centering: worst side's bigger share (55 means 55/45) -> score. PSA's published limits (see docs/plans/grading.md):
# 10: about 55/45 front, 75/25 back; 9: 60/40 front, 90/10 back; 8: 65/35 to 70/30; 7: 70/30; 6: 80/20; 5 and 4: 85/15; 3: 90/10.
FRONT_CENTERING = [(55, 10), (60, 9), (68, 8), (72, 7), (80, 6), (85, 5), (90, 3)]
BACK_CENTERING = [(75, 10), (90, 9), (95, 6)]
# Whitening: share of the edge strip (or corner tip) that looks whitened. Clean cards sit under 0.02 (edges) / 0.08 (corners) in the bench.
EDGE_STEPS = [(0.02, 10), (0.04, 9), (0.07, 8), (0.11, 7), (0.17, 6), (0.25, 5), (0.40, 4)]
CORNER_STEPS = [(0.08, 10), (0.15, 9), (0.25, 8), (0.40, 7), (0.60, 5), (0.80, 4)]
# Back: only the plain blue field away from the printed artwork is searched (ml/grading.py surface), so the share is of that area and clean cards sit near 0.0002.
# The version of our grading rules. Saved grade checks (grade_tracker.py) carry it, so a grade made with older rules can be told apart later. Change it whenever a
# score step, cap or measurement rule changes.
GRADING_VERSION = "2026-12-28"

BACK_SURFACE_STEPS = [(0.0006, 10), (0.0015, 9), (0.003, 8), (0.006, 7), (0.012, 5), (0.025, 3)]
SURFACE_STEPS = [(0.0008, 10), (0.002, 9), (0.004, 8), (0.008, 7), (0.015, 5), (0.03, 3)]
HALF = {"high": 0.8, "medium": 1.2, "low": 1.8}      # half the width of the shown range, by confidence
# A part that a flash or glare spot hid is "not checked": it is never counted as clean, so what is left cannot lift the grade above these caps,
# the confidence drops, and the range widens by WIDEN per hidden part group (at most 3 groups).
SMOOTH_PULL = 3                       # (our own rule) corners or edges this many points under the surface score, on a softened back: the text says sharpening may be the cause
SMOOTH_WIDEN = 1                      # (our own rule) a back measured on a softened copy because the photo is over-sharpened or grainy: the range is this much wider each way
HIDDEN_CAP = {"corners": 8, "edges": 8, "surface": 9, "centering": 9}
CAPPED_TEXT = "{cap} is the most we give when part of it could not be checked."
NO_WEAR_TEXT = " We did not find wear."
WIDEN = 0.4
# A tilted photo that was flattened ("Level it for me"): the far side is out of focus, which hides small wear (tilt bench: thin edge whitening can
# vanish from a blurred far side already at 8 to 12 degrees, while centering stayed within 1 point at every angle that was accepted). So wear scores are capped, the range
# widens and the confidence drops as the tilt grows. (tilt in degrees = analyze()'s estimate)
TILT_PENALTY = 0.15                                  # per degree over TILT_FINE, taken off the estimate (at most TILT_PENALTY_MAX): far-side blur hides small wear
TILT_PENALTY_MAX = 1.5
TILT_DOWN = 0.25                                     # per degree over TILT_FINE, the LOW end of the range goes down by this much more (at most TILT_DOWN_MAX)
TILT_DOWN_MAX = 2.5
TILT_SHARP_WIDEN = 0.2                               # extra half-width when the far edge was measured as sharp as the near one (tilt alone, no blur)
TILT_FINE = 6.0                                      # up to this: nothing changes
TILT_CAP_FROM = ((6.0, 8), (10.0, 7), (14.0, 6))               # (tilt over, cap on corners / edges / surface)
TILT_WIDEN = ((6.0, 0.3), (10.0, 0.6), (16.0, 1.0))  # (tilt over, extra half-width of the range)
SURFACE_HIDDEN_NOTE = 0.15                           # more than this share of the surface under glare: say so and cap


def _score(value, steps, worst=2):
    for limit, s in steps:
        if value <= limit:
            return s
    return worst


def _worst_share(c):
    """The most off-centre side as its bigger share, e.g. (57, 43) -> 57; None when no side could be measured."""
    vals = [max(p) for p in (c.get("lr"), c.get("tb")) if p]
    return max(vals) if vals else None


def _ratio(p):
    return None if not p else f"{max(p)}/{min(p)}"


# ---- centering set by the person: the 8 lines they dragged (outer edge and inner border edge, per side) -> border widths -> left/right, top/bottom ----
CARD_W, CARD_H = 630, 880            # the flat card's size in ml/grading.py (the lines come in px of the picture with a little table round the card)
LINE_GAP = 2.0                       # px: the lines of one side can not touch or cross
MAX_BORDER_SHARE = 0.30              # a printed border wider than this share of the card is not a border (left + right, or top + bottom, at most 0.9 of it)
SIDES = ("left", "top", "right", "bottom")


def centering_from_lines(lines, size):
    """lines = {"outer": {left, top, right, bottom}, "inner": {...}} in px of a picture `size` = [w, h] wide, or {"none": true} (a full-art card with no border).
    -> the "centering" measurement dict (as ml/grading.py makes it, plus "by_user"), or raises ValueError when the numbers make no sense:
    not finite, outside the picture, not in order (outer < inner < inner < outer), or a border wider than a real border can be."""
    if not isinstance(lines, dict):
        raise ValueError("lines")
    if lines.get("none") is True:
        return {"widths": {s: None for s in SIDES}, "lr": None, "tb": None, "hidden_sides": [], "by_user": True, "no_border": True}
    try:
        w, h = float(size[0]), float(size[1])
        o = {k: float(lines["outer"][k]) for k in SIDES}
        i = {k: float(lines["inner"][k]) for k in SIDES}
    except (KeyError, TypeError, ValueError, IndexError):
        raise ValueError("lines")
    if not all(math.isfinite(v) for v in (w, h, *o.values(), *i.values())) or not (50 <= w <= 5000 and 50 <= h <= 5000):
        raise ValueError("numbers")
    if not (0 <= o["left"] and o["right"] <= w and 0 <= o["top"] and o["bottom"] <= h):
        raise ValueError("outside the picture")
    if not (o["left"] + LINE_GAP <= i["left"] and i["left"] + LINE_GAP <= i["right"] and i["right"] + LINE_GAP <= o["right"]
            and o["top"] + LINE_GAP <= i["top"] and i["top"] + LINE_GAP <= i["bottom"] and i["bottom"] + LINE_GAP <= o["bottom"]):
        raise ValueError("order")
    cw, ch = o["right"] - o["left"], o["bottom"] - o["top"]
    if cw < 100 or ch < 140:
        raise ValueError("card too small")
    bl, br, bt, bb = i["left"] - o["left"], o["right"] - i["right"], i["top"] - o["top"], o["bottom"] - i["bottom"]
    if bl + br > 0.9 * MAX_BORDER_SHARE * 3 * cw or max(bl, br) > MAX_BORDER_SHARE * cw or max(bt, bb) > MAX_BORDER_SHARE * ch:
        raise ValueError("border too wide")
    sx, sy = CARD_W / cw, CARD_H / ch
    widths = {"left": bl * sx, "right": br * sx, "top": bt * sy, "bottom": bb * sy}
    return {"widths": widths, "lr": [round(100 * bl / (bl + br)), round(100 * br / (bl + br))],
            "tb": [round(100 * bt / (bt + bb)), round(100 * bb / (bt + bb))], "hidden_sides": [], "by_user": True}


def apply_lines(measure, lines, size):
    """A copy of one photo's measurements with the centering replaced by the person's lines (everything else is left alone: lines change centering only)."""
    out = dict(measure or {})
    out["centering"] = centering_from_lines(lines, size)
    return out


def _centering(front, back):
    fc, bc = (front or {}).get("centering") or {}, (back or {}).get("centering") or {}
    fw, bw = _worst_share(fc), _worst_share(bc)
    parts, score = [], None
    if fw is not None:
        score = _score(fw, FRONT_CENTERING, 2)
    if bw is not None:
        b = _score(bw, BACK_CENTERING, 3)
        score = b if score is None else min(score, b)
    mine = [lab for lab, c in (("front", fc), ("back", bc)) if c.get("by_user")]
    none = [lab for lab, c in (("front", fc), ("back", bc)) if c.get("no_border")]
    if score is None and none:
        return {"score": None, "text": f"Centering not counted: you marked the {' and '.join(none)} as having no border to measure (a full-art card). Set by you.", "hidden": [], "by_user": True}
    if score is None:
        hidden = [f"{lab} {side} border" for lab, c in (("front", fc), ("back", bc)) for side in c.get("hidden_sides", [])]
        extra = f" Not checked, hidden by a bright spot: {', '.join(hidden)}." if hidden else ""
        return {"score": None, "text": "The printed borders could not be measured on these photos (for example full-art cards have no border to measure)." + extra, "hidden": hidden}
    bits = []
    front_unread = bool(front) and not (fc.get("lr") or fc.get("tb"))
    if front_unread:
        score = min(score, HIDDEN_CAP["centering"])           # the front's centering counts most and was not measured: never a top centering score
        bits.append("Front centering was not checked: its printed border could not be read surely (full art, foil or an unclear edge), so only the back's centering counts.")
    one_way = not ((fc.get("lr") and fc.get("tb")) or (bc.get("lr") and bc.get("tb")))
    if one_way and not front_unread and not mine:
        measured = [f"{lab} {name}" for lab, c in (("front", fc), ("back", bc)) for key, name in (("lr", "left/right"), ("tb", "top/bottom")) if c.get(key)]
        score = min(score, HIDDEN_CAP["centering"])           # one direction on one side is too little to say the card is centred
        bits.append(f"Only {' and '.join(measured)} could be measured, never both directions on one side, so this is not a top centering score.")
    if fc.get("lr") or fc.get("tb"):
        bits.append(f"Front: left/right {_ratio(fc.get('lr')) or 'not measured'}, top/bottom {_ratio(fc.get('tb')) or 'not measured'}.")
    if bc.get("lr") or bc.get("tb"):
        bits.append(f"Back: left/right {_ratio(bc.get('lr')) or 'not measured'}, top/bottom {_ratio(bc.get('tb')) or 'not measured'}.")
    bits.append("A card is perfectly centred at 50/50; PSA's top grade allows about 55/45 on the front and 75/25 on the back. Photo measuring is good to about 3 points.")
    half = [lab for lab, c in (("front", fc), ("back", bc)) if bool(c.get("lr")) != bool(c.get("tb"))]
    if half and not mine:
        bits.append(f"The {' and '.join(half)} was only half measured (one direction); the centering lines show the rest as not measured. Move them onto the border and press \"These lines are right\" to count both directions.")
    if mine:
        bits.insert(0, f"Centering set by you ({' and '.join(mine)}): the lines were moved by hand, so this is only as good as where they sit.")
    hidden = [f"{lab} {side} border" for lab, c in (("front", fc), ("back", bc)) for side in c.get("hidden_sides", [])]
    if hidden:
        bits.append(f"Not checked, hidden by a bright spot: {', '.join(hidden)}.")
        score = min(score, HIDDEN_CAP["centering"])
    return {"score": score, "text": " ".join(bits), "front": {"lr": fc.get("lr"), "tb": fc.get("tb")}, "back": {"lr": bc.get("lr"), "tb": bc.get("tb")}, "hidden": hidden, "by_user": bool(mine),
            "steps": {"front": FRONT_CENTERING, "back": BACK_CENTERING}}


UNIFORM_MIN = {"corners": 0.20, "edges": 0.05}       # all four sides/corners at least this "worn" ...
UNIFORM_SPREAD = 2.5                                 # ... and within this factor of each other: that is a measuring problem, not wear
SUSPECT_TEXT = ("Looked the same on all four sides of the {label}, which real wear almost never does. That is more likely the table, the outline "
                "or the light than wear, so it was not counted. Retake on a plain, even surface in good light.")


OVERSHOOT_TEXT = ("Not checked: on the {label}, the outline runs past the card at the {name} (a leaning or bent card, or a photo taken at an angle), "
                  "so that part was not measured. Lay the card flat and retake it to have it counted.")
UNMARKED_TEXT = ("Not checked: the {label} read slightly worn, but there is no spot on the photo to point at (sharpening, noise or the light can do that), "
                 "so no points were taken off for it.")
CORNER_MARK_SHARE = 0.08                              # a corner is circled on the photo above this share (the same number as the first score step)


def _marked(d, key):
    """Is there something on the photo the person can see for this wear? Corners: a circled corner. Edges: a circled spot along an edge."""
    if key == "corners":
        return any((v.get("share") or 0) > CORNER_MARK_SHARE for v in d.values())
    return any(v.get("spots") for v in d.values())


UNREADABLE_TEXT = ("Not checked: the {label} have no plain printed border to compare with (foil, silver or full-art cards), so peeling, dirt or chips cannot be told "
                   "from the artwork. The back's plain blue border shows wear best.")


# Why a part was not checked. A bright spot is only named when there really was one.
NOT_CHECKED = {
    "glare": "A bright spot hid part of the card ({parts}). Flash is fine, but light from the side shows scratches better, and a bright spot hides what is under it.",
    "no_border": "Not checked: {parts}. There is no plain printed border to compare with there (foil, silver or full-art cards).",
    "no_flat": "Not checked: {parts}. There is no plain area there to look for scratches on.",
    "overshoot": "Not checked: {parts}. The outline runs past the card there (a leaning or bent card, or a photo taken at an angle).",
    "unsure": "Not checked: {parts}. The reading there could not be trusted, so no points were taken off for it.",
}


def _listed(words):
    return ", ".join(words[:-1]) + " and " + words[-1] if len(words) > 1 else "".join(words)


def _not_checked_asks(sub):
    """The first lines of the result: every part that was not checked, named once, under its true reason."""
    by_reason = {}
    for key in ("centering", "corners", "edges", "surface"):
        v = sub[key]
        for part in v.get("hidden") or []:
            reason = v.get("why", {}).get(part, "glare")
            name = f"{part} surface" if part in ("front", "back") and key == "surface" else part
            parts = by_reason.setdefault(reason, [])
            if name not in parts:
                parts.append(name)
    return [NOT_CHECKED[r].format(parts=_listed(p)) for r, p in by_reason.items()]


def _worn(photos, key, steps, pick, suspect=None, seen=None):
    """-> (score or None, where it is worn, parts that were hidden by glare = not checked).
    suspect: a dict that gets {label: sentence} for every photo whose four corners (or four edges) all read the same strong wear: not counted."""
    vals, where, hidden, why = [], [], [], {}
    for label, ph in photos:
        d = (ph or {}).get(key)
        if not d:
            continue
        shares = {}
        for n, v in d.items():
            if v.get("overshoot") and suspect is not None:
                suspect[f"{label} {n}"] = OVERSHOOT_TEXT.format(label=label, name=f"{n} corner" if key == "corners" else f"{n} edge")
        unread = [n for n, v in d.items() if v.get("unreadable")]
        if unread and suspect is not None:
            suspect[f"{label} {key}"] = UNREADABLE_TEXT.format(label=f"{label} {key}")
        for name, v in d.items():
            if v.get("share") is None:
                part = f"{label} {key}" if v.get("unreadable") else f"{label} {name}"
                why[part] = "no_border" if v.get("unreadable") else "overshoot" if v.get("overshoot") else "glare"
                if part not in hidden:                               # (a side with no plain border is one part, not one per corner)
                    hidden.append(part)
            else:
                shares[name] = v["share"]
        if not shares:
            continue
        if label == "back" and len(shares) == 4 and min(shares.values()) >= UNIFORM_MIN[key] and max(shares.values()) <= UNIFORM_SPREAD * min(shares.values()):
            if suspect is not None:
                suspect[f"{label} {key}"] = SUSPECT_TEXT.format(label=f"{label} {key}")
            hidden.append(f"{label} {key}")                              # not checked (never clean, never worn)
            why[f"{label} {key}"] = "unsure"
            if seen is not None:
                seen["doubt"] = True
            continue
        if _score(pick(shares), steps, 2) < 10 and not _marked(d, key):
            # points would come off but there is no spot the person could look at: a reading nobody can check is not counted (not checked)
            if suspect is not None:
                suspect[f"{label} {key}"] = UNMARKED_TEXT.format(label=f"{label} {key}")
            hidden.append(f"{label} {key}")
            why[f"{label} {key}"] = "unsure"
            if seen is not None:
                seen["doubt"] = True                             # something did read worn: never follow up with "we did not find wear"
            continue
        worst_name = max(shares, key=shares.get)
        vals.append(pick(shares))
        if shares[worst_name] > steps[1][0]:
            where.append(f"{label} {worst_name}")
    if seen is not None:
        seen["why"] = why
    if not vals:
        return None, [], hidden
    score = _score(max(vals), steps, 2)
    if seen is not None:
        seen["clean"] = not where and score >= 9          # nothing was found on the parts that were read
    if hidden:
        score = min(score, HIDDEN_CAP[key])
    return score, where, hidden


def _hidden_text(hidden, what):
    return f" Not checked, hidden by a bright spot: {', '.join(hidden)}." if hidden else ""


# Heavy wear: our own estimate (no published count). Bare paper showing on two or more corners (each at least 15 % of its tip), or on two or more
# edges (each at least 12 % of the strip), is the mark of a card that is rarely above a PSA 3 / Heavily Played. Measured on a back that looks worn only
# in paper-white (see ml/grading._paper_white); owner backs: heavily damaged 2 to 4 peeled corners, clean backs none.
CREASE_GRADE = 2                                           # with a long crease (published: PSA says clear creasing with other defects is about a PSA 2)
SURFACE_SUSPECT, SURFACE_WIDEN = 6, 2                      # surface score at or below this: creases are suspected
PEELED_CORNER_SHARE, PEELED_EDGE_SHARE, PEELED_MIN_PARTS, PEELED_CAP = 0.15, 0.12, 2, 3


def _peeled(photos, key, limit):
    n = 0
    for _, ph in photos:
        for v in ((ph or {}).get(key) or {}).values():
            if v.get("paper") and v.get("share") is not None and v["share"] >= limit:
                n += 1
    return n


RIM_CORNER_SHARE, RIM_MIN_CORNERS, RIM_CAP = 0.40, 3, 4      # (the shares are measured in ml/grading.corner_rim) white on the curve of 3 or more back corners: our own estimate


def _rim_corners(back):
    """Corners of the back whose rounded curve is white (judged only where the table outside is dark; one corner alone is table light and never counts)."""
    hit = [n for n, v in ((back or {}).get("corners") or {}).items() if (v.get("rim") or 0) >= RIM_CORNER_SHARE]
    return hit if len(hit) >= RIM_MIN_CORNERS else []


def _corners(front, back):
    suspect = {}
    heavy = False
    seen = {}
    s, where, hidden = _worn([("front", front), ("back", back)], "corners", CORNER_STEPS, lambda sh: max(sh.values()), suspect, seen)
    rim = _rim_corners(back)
    if rim:
        s = RIM_CAP if s is None else min(s, RIM_CAP)
        suspect["rim corners"] = f"The rounded curve of {len(rim)} back corners ({', '.join(rim)}) is white: whitening, not clean paper. (Our own rule: three or more white corners cap the corners at {RIM_CAP}.)"
    if _peeled([("front", front), ("back", back)], "corners", PEELED_CORNER_SHARE) >= PEELED_MIN_PARTS:
        n = _peeled([("front", front), ("back", back)], "corners", PEELED_CORNER_SHARE)
        s = PEELED_CAP if s is None else min(s, PEELED_CAP)
        suspect["peeled corners"] = f"{n} corners show bare, peeled paper: heavy wear. (Our own rule: two or more peeled corners keep a card at 3 or lower.)"
        heavy = True
    glare = [h for h in hidden if h not in suspect]
    note = " ".join(suspect.values())
    if s is None:
        return {"score": None, "text": "Corners could not be checked." + _hidden_text(glare, "corners") + (" " + note if note else ""), "hidden": hidden, "why": seen.get("why", {})}
    text = "Corners look sharp and clean." if (s >= 9 and not hidden) else ("Whitening or wear at: " + ", ".join(where) + ". Rounded or whitened tips lower the grade." if where else "Corners that could be seen look clean.")
    if rim:
        text = "Whitening along the rounded curve of the back corners: " + ", ".join(rim) + ". Rounded or whitened tips lower the grade."
    elif back and back.get("corners") and all(v.get("rim", "n/a") is None for v in back["corners"].values()):
        text = text.replace("Corners look sharp and clean.", "Corners look clean where they could be judged.")
        note += " The thin white rim along the back's corner curves could not be judged on this light table."
    return {"score": s, "text": text + _hidden_text(glare, "corners") + (" " + note if note else ""), "hidden": hidden, "why": seen.get("why", {}), "heavy": heavy, "clean": seen.get("clean", False) and not seen.get("doubt")}


def _edges(front, back):
    suspect = {}
    heavy = False
    seen = {}
    s, where, hidden = _worn([("front", front), ("back", back)], "edges", EDGE_STEPS, lambda sh: max(max(sh.values()), 1.5 * sum(sh.values()) / len(sh)), suspect, seen)
    if _peeled([("front", front), ("back", back)], "edges", PEELED_EDGE_SHARE) >= PEELED_MIN_PARTS:
        n = _peeled([("front", front), ("back", back)], "edges", PEELED_EDGE_SHARE)
        s = PEELED_CAP if s is None else min(s, PEELED_CAP)
        suspect["peeled edges"] = f"{n} edges show white, peeled paper: heavy wear. (Our own rule: two or more peeled edges keep a card at 3 or lower.)"
        heavy = True
    glare = [h for h in hidden if h not in suspect]
    note = " ".join(suspect.values())
    if s is None:
        return {"score": None, "text": "Edges could not be checked." + _hidden_text(glare, "edges") + (" " + note if note else ""), "hidden": hidden, "why": seen.get("why", {})}
    text = "Edges look clean, with no visible whitening." if (s >= 9 and not hidden) else ("Whitening along: " + ", ".join(where) + ". The back's blue border shows chips best." if where else "Edges that could be seen look clean.")
    return {"score": s, "text": text + _hidden_text(glare, "edges") + (" " + note if note else ""), "hidden": hidden, "why": seen.get("why", {}), "heavy": heavy, "clean": seen.get("clean", False) and not seen.get("doubt")}


def _surface(front, back):
    bs, fs = (back or {}).get("surface") or {}, (front or {}).get("surface") or {}
    b, f = bs.get("share"), fs.get("share")
    soft_front = bool(fs.get("noflat")) and bool((back or {}).get("smoothed"))      # a sharpened or grainy front has no flat area left: that is the sharpening, not a bright spot
    hid = [lab for lab, d in (("back", bs), ("front", fs)) if not (lab == "front" and soft_front) and ((d.get("hidden") or 0) > SURFACE_HIDDEN_NOTE or (d and d.get("share") is None and (d.get("hidden") or 0) > 0.5))]
    why = {lab: "no_flat" if d.get("noflat") else "glare" for lab, d in (("back", bs), ("front", fs)) if lab in hid}
    note = "".join(f" Part of the {lab} surface was under a bright spot and was not checked." if why[lab] == "glare"
                   else f" The {lab} surface has no plain area to look for scratches on, so it was not checked." for lab in hid)
    cap = HIDDEN_CAP["surface"] if hid else 10
    if b is not None and _score(b, BACK_SURFACE_STEPS, 2) < 10 and not bs.get("spots") and not (f is not None and fs.get("spots")):
        return {"score": None, "text": "Surface not checked: faint lines were read, but there is no spot on the photo to point at, so nothing was counted against the card." + note,
                "confidence": "low", "hidden": hid + ["back surface"], "why": {**why, "back surface": "unsure"}}
    if b is not None:
        s = min(_score(b, BACK_SURFACE_STEPS, 2), cap)
        if f is not None and f > 0.015:                    # the front is only used when it clearly shows lines, and counts less
            s = min(s, _score(f, SURFACE_STEPS, 2) + 1)
        text = ("No scratches found in the plain blue areas of the back." if s >= 9 else
                "Thin light lines found in the plain blue areas of the back. They can be scratches or dents; look at the marked spots in good light.")
        text += " The printed logos, swirls and ball hide scratches, so only the plain areas could be checked."
        return {"score": s, "text": text + note, "confidence": "low", "hidden": hid, "why": why}
    if f is not None:
        s = min(10, _score(f, SURFACE_STEPS, 2) + 1, cap)
        return {"score": s, "text": "Only the plain areas of the front could be checked (the artwork hides scratches), so this is a rough guess." + note, "confidence": "low", "hidden": hid, "why": why}
    return {"score": None, "text": "The surface could not be checked from these photos." + note, "confidence": "low", "hidden": hid, "why": why}


def _confidence(front, back, sub):
    if not front or not back:
        return "low"
    missing = sum(1 for k in ("centering", "corners", "edges", "surface") if sub[k]["score"] is None)
    fc, bc = front.get("centering") or {}, back.get("centering") or {}
    gaps = int(not (fc.get("lr") and fc.get("tb"))) + int(not (bc.get("lr") and bc.get("tb")))
    n_hidden = sum(len(sub[k].get("hidden") or []) > 0 for k in ("centering", "corners", "edges", "surface"))
    if missing >= 2 or gaps >= 3 or n_hidden >= 3:
        return "low"
    if n_hidden:
        return "medium"
    if missing == 1 or gaps >= 1 or sub["surface"].get("confidence") != "medium":
        return "medium"
    return "high"


def condition_of(est):
    for lim, name in ((8, "NM"), (6, "LP"), (4, "MP"), (2, "HP")):
        if est >= lim:
            return name
    return "DMG"


def _tilt_state(front, back):
    """-> (tilt in degrees, how sure we are the far side is as sharp as the near side).
    The tilt is the biggest among the photos (flattened or not: the same photo must give the same grade with "Level it for me" on or off).
    far side: "sharp" = the far outer edge was measured as crisp as the near one (ml far_side_blur), so nothing is hidden by blur;
              "blurred" = it was measured softer; "unknown" = the edge was too faint to measure (a dark card on a dark table) or the key is missing."""
    worst, state = 0.0, "sharp"
    order = {"sharp": 0, "unknown": 1, "blurred": 2}
    for p in (front, back):
        if not p:
            continue
        t = p.get("tilt") or 0.0
        if t <= TILT_FINE:
            continue
        fb = p.get("far_blur")
        st = "unknown" if not isinstance(fb, dict) else ("blurred" if fb.get("blurred") else "sharp")
        worst = max(worst, t)
        if order[st] > order[state]:
            state = st
    return worst, state


def _tilt(front, back):
    return _tilt_state(front, back)[0]


SOFT_CAP, SOFT_WIDEN = 8, 2          # (our own rule) a photo the person carried on with although it was blurry / small / under glare: no top grade, a wider range
SOFT_WORDS = {"blurry": "blurry", "too_small": "small in the picture", "glare": "partly under a bright spot"}


# ---- the person's own look at the surface (feature/scratch-question): tilt the card under a lamp, then say none / light / deep for scratches and for dents or
# creases, per side. The answer can only LOWER the surface score, never raise it, and "none" changes nothing (we cannot tell if a hidden or badly read surface is
# clean). Skipping gives exactly today's result. These steps are OUR OWN ESTIMATE, not a published rule (PSA's published standards only say that surface
# scratches, print lines and dents lower a grade, and that clear creasing keeps a card at about PSA 2 or lower): light scratches keep a card at 8 or lower
# (PSA 8 allows slight surface wear), deep scratches at 5, light dents or creases at 7, deep ones at 4. ----
# A crease the person sees themselves is the one thing we can be sure of, so it holds the WHOLE grade, not only the surface part. PSA's public grade scale (found
# by search on psacard.com/gradingstandards; we could not open the page itself to read it ourselves) allows a crease first in its 4 tier ("a light crease may be
# visible") and 3 tier ("a crease may be visible"), and several creases at 2: our rule keeps a light crease (seen only when tilted) at 4 or lower and a clear one
# (seen straight on) at 3 or lower. The caps are still OUR OWN rule; PSA gives words, not numbers for this.
ANSWER_LEVELS = ("none", "light", "deep")
CREASE_LEVELS = ("none", "light", "clear")
SCRATCH_CAP = {"none": 10, "light": 8, "deep": 5}
DENT_CAP = {"none": 10, "light": 7, "deep": 4}
CREASE_ANSWER_CAP = {"none": 10, "light": 4, "clear": 3}      # on the whole grade
SURVEY_SIDES = ("front", "back")
SURVEY_KINDS = (("scratches", SCRATCH_CAP, "scratches"), ("dents", DENT_CAP, "dents"))
LEVELS_OF = {"scratches": ANSWER_LEVELS, "dents": ANSWER_LEVELS, "creases": CREASE_LEVELS}


def clean_answers(raw):
    """The browser's answers -> {side: {scratches, dents}} with only the questions that were answered, or {} (skipped). Anything odd is refused (ValueError)."""
    if raw in (None, {}, []):
        return {}
    if not isinstance(raw, dict) or set(raw) - set(SURVEY_SIDES):
        raise ValueError("answers")
    out = {}
    for side, a in raw.items():
        if a in (None, {}):
            continue
        if not isinstance(a, dict) or set(a) - set(LEVELS_OF):
            raise ValueError("answers")
        for k, v in a.items():
            if v is None:
                continue
            if v not in LEVELS_OF[k]:
                raise ValueError("answers")
            out.setdefault(side, {})[k] = v
    return out


def _apply_survey(sub, answers):
    """Lower the surface score by the person's answers. Returns (the sentences for the asks list, the cap a crease puts on the WHOLE grade) and sets sub['surface']['source']."""
    entry = sub["surface"]
    photos = entry["score"]
    caps, notes = [], []
    for side in SURVEY_SIDES:
        for key, table, words in SURVEY_KINDS:
            level = (answers.get(side) or {}).get(key)
            if level is None:
                continue
            if level == "none":
                notes.append(f"You said no {words} on the {side}. That does not change the score: a part we could not see well is never made clean by an answer.")
            else:
                caps.append(table[level])
                notes.append(f"You said {level} {words} on the {side}.")
    crease_cap = 10
    for side in SURVEY_SIDES:
        level = (answers.get(side) or {}).get("creases")
        if level is None:
            continue
        if level == "none":
            notes.append(f"You said no creases on the {side}. That does not change the score: a part we could not see well is never made clean by an answer.")
        else:
            crease_cap = min(crease_cap, CREASE_ANSWER_CAP[level])
            caps.append(CREASE_ANSWER_CAP[level])
            notes.append(f"You said a {'light crease (seen only when tilted)' if level == 'light' else 'clear crease (seen straight on)'} on the {side}. A crease you see yourself holds the whole grade at {CREASE_ANSWER_CAP[level]} or lower.")
    lowest = min(caps) if caps else None
    final = photos
    if lowest is not None:
        if photos is None:
            others = [o["score"] for k, o in sub.items() if k != "surface" and o["score"] is not None]
            if others and lowest < min(others):             # a group the photos could not read is only ever pulled down, below everything else we know
                final = lowest
        elif lowest < photos:
            final = lowest
    entry["source"] = {"photos": photos, "you": lowest if lowest is not None and final == lowest and final != photos else None,
                       "text": ("Surface score " + (str(photos) if photos is not None else "unread") + " comes from the photos"
                                + ("; the answers you gave lowered it to " + str(final) + "." if final != photos else "; your answers did not lower it."))}
    entry["score"] = final
    entry["text"] = (entry.get("text") or "") + " " + entry["source"]["text"]
    return notes, crease_cap


_CONF_RANK = {"low": 0, "medium": 1, "high": 2}


def _unchecked(sub, front, back):
    """{side: [the parts of that photo that were not checked]}, so the page never words a picture with no circles as a clean bill of health."""
    out = {}
    for side, photo in (("front", front), ("back", back)):
        if not photo:
            continue
        parts = [k for k, v in sub.items() if any(h == side or h.startswith(side + " ") for h in v.get("hidden") or [])]
        cen = photo.get("centering") or {}
        if "centering" not in parts and not (cen.get("lr") or cen.get("tb") or cen.get("no_border")):
            parts.insert(0, "centering")
        out[side] = parts
    return out


def _never_better(base, r):
    """Last guard: with the person's answers the grade, both ends of the range and the confidence are never above what the photos alone gave."""
    if not (base.get("ok") and r.get("ok")):
        return r
    r["grade"] = min(r["grade"], base["grade"])
    r["range"] = [min(r["range"][0], base["range"][0]), min(r["range"][1], base["range"][1])]
    if _CONF_RANK[r["confidence"]] > _CONF_RANK[base["confidence"]]:
        r["confidence"] = base["confidence"]
    return r


def combine(front, back=None, answers=None, _core=False):
    """front, back: the "centering"/"edges"/"corners"/"surface" dictionaries from ml/grading.py (back may be None).
    answers: the person's own look at the surface (see clean_answers); skipped or empty gives exactly the result without it."""
    if not _core:
        answers = clean_answers(answers)
        if answers:
            return _never_better(combine(front, back), combine(front, back, answers, _core=True))
    answers = answers or {}
    sub = {"centering": _centering(front, back), "corners": _corners(front, back), "edges": _edges(front, back), "surface": _surface(front, back)}
    survey_notes, crease_cap = _apply_survey(sub, answers) if answers else ([], 10)
    scores = [v["score"] for v in sub.values() if v["score"] is not None]
    if not scores:
        return {"ok": False, "error": "Nothing could be measured. Retake both photos on a plain surface that differs in colour from the card's border."}
    # A part hidden by a bright spot is no better than the worst thing we CAN see on the card: hiding the worst spot must never lift the
    # grade. (A clean card keeps a high score, because then the worst visible thing is high too.)
    for k, v in sub.items():
        if v.get("hidden"):
            others = [o["score"] for ok_, o in sub.items() if ok_ != k and o["score"] is not None]
            worst_other = min(others) if others else None
            if worst_other is not None:
                v["score"] = worst_other if v["score"] is None else min(v["score"], worst_other)
            if v["score"] is not None and k in HIDDEN_CAP:                  # not read at all = never a top grade (the cap that read-but-partly-hidden parts get)
                v["score"] = min(v["score"], HIDDEN_CAP[k])
    tilt, far = _tilt_state(front, back)
    cap = next((c for over, c in reversed(TILT_CAP_FROM) if tilt > over), None) if far != "sharp" else None
    if cap is not None:                                  # a flattened photo cannot show small wear on its far side: never counted as clean
        for k in ("corners", "edges", "surface"):
            if sub[k]["score"] is not None:
                sub[k]["score"] = min(sub[k]["score"], cap)
    scores = [v["score"] for v in sub.values() if v["score"] is not None]
    low, mean = min(scores), sum(scores) / len(scores)
    est = low + 0.35 * (mean - low)          # the worst part limits the grade (like PSA), the rest pulls it up a little
    heavy = any(v.get("heavy") for v in sub.values())
    if heavy:                                # peeled corners or edges: a good centering or surface must not pull a heavily worn card up
        est = min(est, float(PEELED_CAP))
    over = max(0.0, tilt - TILT_FINE) if far == "blurred" else 0.0     # the estimate and the low end only move when the far side was MEASURED soft
    est -= min(TILT_PENALTY_MAX, TILT_PENALTY * over)
    down = min(TILT_DOWN_MAX, TILT_DOWN * over)
    conf = _confidence(front, back, sub)
    if far != "sharp" and tilt > TILT_WIDEN[-1][0]:
        conf = "low"
    elif far != "sharp" and tilt > TILT_WIDEN[1][0] and conf == "high":
        conf = "medium"
    groups_hidden = sum(len(sub[k].get("hidden") or []) > 0 for k in ("centering", "corners", "edges", "surface"))
    tilt_widen = next((w for over_, w in reversed(TILT_WIDEN) if tilt > over_), 0.0)
    half = HALF[conf] + WIDEN * min(3, groups_hidden) + (tilt_widen if far != "sharp" else min(tilt_widen, TILT_SHARP_WIDEN))
    grade = max(1, min(10, round(est)))
    lo, hi = max(1, round(est - half - down)), min(10, round(est + half))
    if hi == lo:
        hi = min(10, lo + 1) if lo < 10 else lo
        lo = hi - 1 if hi == lo and lo > 1 else lo
    soft = [(side, s) for side, ph in (("front", front), ("back", back)) for s in ((ph or {}).get("soft") or [])]
    if soft:                                 # the person carried on with a blurry / small / glare-hit photo: measured, but never trusted like a good one
        grade = min(grade, SOFT_CAP)
        lo, hi = max(1, lo - SOFT_WIDEN), min(10, hi + SOFT_WIDEN)
        conf = "low"
    asks = list(survey_notes)
    for side, s in soft:
        asks.append(f"You chose to carry on with the {side} photo although it was {SOFT_WORDS.get(s['code'], 'not good enough')}. It was measured as well as it can be, but the grade is "
                    f"held at {SOFT_CAP} or lower and the range is wider ({SOFT_WIDEN} points each way). A sharp, close photo would be more exact.")
    # Many thin light lines on the back's plain blue area can be scratches, dents or CREASES. A crease cannot be measured here (tried: straight-line
    # search on the flattened back, with and without the owners' clean backs as a reference: no clean-from-creased separation), so it is only suspected:
    # the likely range reaches two points lower and the text says why. (Our own rule; a published rule: a crease over 20 mm is Heavily Played at best.)
    ssc = sub["surface"]["score"]
    crease = None
    if ssc is not None and ssc <= SURFACE_SUSPECT:
        crease = {"suspected": True, "without": grade, "range_without": [lo, hi], "with": CREASE_GRADE}   # what the headline shows instead of one grade
        lo = max(1, lo - SURFACE_WIDEN)
        asks.append("Many thin light lines show on the back. They may be creases or bends, which these photos cannot measure for sure; a long crease would "
                    "lower the grade a lot (a crease over 20 mm is Heavily Played at best, and clear creasing usually means about a PSA 2). The range is wider downward for that.")
    if heavy:
        asks.append("Heavy wear: bare, peeled paper shows on several corners or edges. The grade is held at 3 or lower, and creases or bends, which these photos cannot show, would lower it further.")
    if groups_hidden:
        asks.extend(_not_checked_asks(sub))
        asks.append("Because part of the card was not checked, the range is wider.")
    if tilt > TILT_FINE and far == "sharp":
        asks.append(f"The photo was tilted about {round(tilt)}°. The far edge was measured as sharp as the near one, so no small wear is hidden by blur; the range is only a little wider.")
    elif tilt > TILT_FINE:
        asks.append(f"The photo was tilted about {round(tilt)}°. " + ("The far side measured softer than the near side" if far == "blurred" else "The far edge was too faint to tell if it is blurred")
                    + ", which can hide small wear, so the range is wider" + (" and the wear scores are capped" if cap is not None else "")
                    + ". A flat photo, with the phone straight above the card, is more exact.")
    if not back:
        asks.append("Add a photo of the back: edge whitening and scratches show best there.")
    if sub["centering"]["score"] is None and front:
        asks.append("Centering could not be measured. If the card has a printed border, retake the front with even light, on a plain surface that differs in colour from the card's border.")
    if any((ph or {}).get("smoothed") for ph in (front, back)):          # an over-sharpened or grainy back was measured on a softened copy: fine scratches are less certain
        conf = "low"                                                    # a softened back is never trusted like a plain photo (fine wear and the halo on edges and corners cannot be told apart for sure)
        lo, hi = max(1, lo - SMOOTH_WIDEN), min(10, hi + SMOOTH_WIDEN)
        asks.append("The photo of the back looks over-sharpened or grainy (many phones do this). Sharpening makes bright edges and fine grain look like wear, so it was measured on a softened copy, "
                    "fine scratches are less certain, and the range is wider. A photo with sharpening turned off, or the phone's plain camera mode, is more exact.")
        sc = {k: sub[k]["score"] for k in ("corners", "edges", "surface")}
        rim = [sc[k] for k in ("corners", "edges") if sc[k] is not None]
        if rim and sc["surface"] is not None and min(rim) <= sc["surface"] - SMOOTH_PULL:
            asks.append("The corners or edges pull this grade far below the surface, and on an over-sharpened photo that can be the sharpening itself: it puts a bright rim along every edge "
                        "that looks like whitening. Please take a plain photo (sharpening off, or the phone's plain camera mode) and check again before you trust this grade.")
    if crease_cap < 10:                      # a crease the person sees holds the whole grade (and the whole range) down
        grade = min(grade, crease_cap)
        lo, hi = min(lo, crease_cap), min(hi, crease_cap)
        est = min(est, float(crease_cap))
        if crease:
            crease = None                          # the person's own answer is surer than our "suspected": the headline is one grade again
    for k in ("corners", "edges"):                       # a score sitting at the cap is not wear: say so next to the number
        v = sub[k]
        clean = v.pop("clean", False)
        if v.get("hidden") and v["score"] == HIDDEN_CAP[k]:
            v["cap_note"] = CAPPED_TEXT.format(cap=HIDDEN_CAP[k]) + (NO_WEAR_TEXT if clean else "")
    unchecked = _unchecked(sub, front, back)
    for v in sub.values():
        v.pop("why", None)
    return {"ok": True, "grade": grade, "range": [lo, hi], "confidence": conf, "condition": condition_of(est), "crease": crease, "subscores": sub,
            "unchecked": unchecked,
            "limits": "Cannot see creases, bends, ink loss or marks that are not in the photos.", "asks": asks, "disclaimer": DISCLAIMER}
