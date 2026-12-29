"""Grade check, photo side (ML venv: numpy + Pillow only).
analyze(photo) finds the card, refuses bad photos with a specific retake ask, straightens the card and measures it.
It never invents a number: a measure it cannot take comes back as None. Plan and numbers: docs/plans/grading.md."""
import base64
import io
from collections import deque

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

import card_lines

W, H = 630, 880                      # the straightened card (63 x 88 mm card at 10 px per mm)
SMALL = 240                          # card finding runs on a small copy
BLUR_MIN = 60.0                      # variance of the Laplacian on the straightened card below this = blurry (tuned in ml/grade_bench.py)
FILL_MIN = 0.22                      # the card must cover at least this share of the photo
LEVEL_SKEW_MAX = 0.78                # with "Level it for me": the limit found by measuring (tilt_bench.py)
LEVEL_ASPECT_TOL = 0.07
TILT_DEG_PER_SKEW = 90.0             # tilt in degrees is about 90 x (1 - skew) (measured, +-20 %: the tilt bench)
LEVEL_FLAT_SKEW = 0.96               # above this the photo is flat enough that nothing is said about leveling
TILT_TEXT_LEVEL = "The card is tilted too far for us to flatten it reliably. Hold the phone higher, straight above the card, with the phone parallel to the table (the level guide in the camera helps)."
SKEW_MAX = 0.80                      # the shorter of two opposite sides must be >= this share of the longer one
ASPECT = 88 / 63
ASPECT_TOL = 0.12
GLARE_REFUSE_SHARE = 0.30            # refuse when flash/glare (with its margin) hides more than this share of the card ... (chosen from ml/flash_bench.py, see docs/learning/grading.md)
GLARE_REFUSE_CORNERS = 3             # ... or hides this many of the 4 corner tips ...
GLARE_REFUSE_EDGES = 3               # ... or this many of the 4 edges
GLARE_CELL = 0.22                    # share of a 3x3 grid cell that is blown-out white = glare there
MIN_CARD_PX = 280                    # the card's shorter side in the photo, in pixels
INSIDE_STEPS = (0.3, 0.5, 0.75, 1.0)     # inside sample distances, as shares of the outside step (the step grows with the photo, so the check follows the photo's size)
EDGE_CONTRAST_MIN = 45.0             # sum of R,G,B differences across a card side; below this the edge blends into the table
EDGE = 9                             # px: the strip along the outside that counts as "the edge"
SKIP = 44                            # px at each end of an edge left to the corner test (rounded corners are not edge wear)
CORNER = 56                          # px: square at each corner
CELL_NAMES = [["top left", "top", "top right"], ["left", "middle", "right"], ["bottom left", "bottom", "bottom right"]]


def _perspective_coeffs(src, dst):
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        B += [u, v]
    return np.linalg.solve(np.array(A, dtype=np.float64), np.array(B, dtype=np.float64)).tolist()


# ---------- finding the card ----------

def _otsu(vals):
    hist, edges = np.histogram(vals, bins=64)
    p = hist / max(1, hist.sum())
    w = np.cumsum(p)
    m = np.cumsum(p * (edges[:-1] + edges[1:]) / 2)
    mt = m[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (mt * w - m) ** 2 / (w * (1 - w))
    if not np.isfinite(s).any():                                  # one flat colour: there is nothing to split
        return float(np.mean(vals)) if len(vals) else 0.0
    return float(edges[int(np.nanargmax(s))])


def _largest_blob(mask):
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    best = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if seen[y0, x0]:
            continue
        comp = []
        dq = deque([(y0, x0)])
        seen[y0, x0] = True
        while dq:
            y, x = dq.popleft()
            comp.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    dq.append((ny, nx))
        if len(comp) > len(best):
            best = comp
    return best


def _quad_of(comp, shape):
    """Four extreme points of a blob -> (quad in small-image px, rectangularity, touches the photo edge)."""
    h, w = shape
    pts = np.array(comp, dtype=np.float32)[:, ::-1]                    # (x, y)
    best_t, best_a = 0.0, None
    for deg in range(-40, 41, 2):                                      # turn the points until their bounding box is smallest = the card's tilt
        r = np.radians(deg)
        u = pts[:, 0] * np.cos(r) + pts[:, 1] * np.sin(r)
        v = -pts[:, 0] * np.sin(r) + pts[:, 1] * np.cos(r)
        ar = float((u.max() - u.min()) * (v.max() - v.min()))
        if best_a is None or ar < best_a:
            best_a, best_t = ar, r
    u = pts[:, 0] * np.cos(best_t) + pts[:, 1] * np.sin(best_t)
    v = -pts[:, 0] * np.sin(best_t) + pts[:, 1] * np.cos(best_t)
    sm, df = u + v, u - v
    q = np.array([pts[sm.argmin()], pts[df.argmax()], pts[sm.argmax()], pts[df.argmin()]], dtype=np.float64)   # TL, TR, BR, BL (in the turned frame)
    x, y = pts[:, 0], pts[:, 1]
    touches = bool(x.min() <= 1 or y.min() <= 1 or x.max() >= w - 2 or y.max() >= h - 2)
    area = 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1)))
    return q, min(1.0, len(comp) / max(area, 1.0)), touches, area


def _cardness(q, rect, touches):
    """How much a four-point shape looks like a photographed card (0..1+): filled rectangle, 63:88 shape, not cut by the frame."""
    t, b = np.hypot(*(q[1] - q[0])), np.hypot(*(q[2] - q[3]))
    l, r = np.hypot(*(q[3] - q[0])), np.hypot(*(q[2] - q[1]))
    w, h = (t + b) / 2, (l + r) / 2
    if w < 1 or h < 1:
        return 0.0
    asp = max(h / w, w / h)
    score = rect - abs(asp / ASPECT - 1) * 1.5
    return score - (0.15 if touches else 0.0)


def _find_card_blob(img):
    """-> (quad [TL, TR, BR, BL] in image pixels, share of the photo the card covers, touches_edge) or None.
    Tries a few colour thresholds and a few 'cut thin links' sizes and keeps the most card-like shape."""
    w0, h0 = img.size
    s = SMALL / max(w0, h0)
    small = img.resize((max(8, int(w0 * s)), max(8, int(h0 * s))), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.2))
    a = np.asarray(small, dtype=np.float32)
    h, w = a.shape[:2]
    ring = np.concatenate([a[:max(2, h // 30)].reshape(-1, 3), a[-max(2, h // 30):].reshape(-1, 3),
                           a[:, :max(2, w // 30)].reshape(-1, 3), a[:, -max(2, w // 30):].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    dist = np.sqrt(((a - bg) ** 2).sum(axis=2))
    t0 = max(18.0, _otsu(dist.ravel()))
    best = None
    for tm in (1.0, 1.5):
        raw = Image.fromarray(((dist > t0 * tm) * 255).astype(np.uint8))
        for k in (0, 5, 9):                                            # opening: erode then dilate by k px (cuts thin bridges to background clutter)
            m = raw if k == 0 else raw.filter(ImageFilter.MinFilter(k)).filter(ImageFilter.MaxFilter(k))
            comp = _largest_blob(np.asarray(m) > 0)
            if len(comp) < 0.02 * h * w:
                continue
            q, rect, touches, area = _quad_of(comp, (h, w))
            sc = _cardness(q, rect, touches) + 0.6 * area / (h * w)       # prefer the whole card over an inner rectangle
            if best is None or sc > best[0]:
                best = (sc, q, area, touches)
    if best is None:
        return None
    _, q, area, touches = best
    return [(float(px) / s, float(py) / s) for px, py in q], float(area / (h * w)), touches


def _len(p, q):
    return float(np.hypot(p[0] - q[0], p[1] - q[1]))


def edge_contrast(img, quad, step=None):
    """Average colour difference between just inside and just outside each side of the found card, on its four sides.
    A low number on a side means the edge blends into the background there (so the finder cannot be trusted).
    The card is found on a 240 px copy, so its corners can be a few photo pixels off: the sample distance grows with the
    photo (2.2% of its long side, 13 px at least) so a sharp edge is never missed by landing on the wrong side of it."""
    a = np.asarray(img, dtype=np.float32)
    h, w = a.shape[:2]
    step = step or max(13, int(round(0.022 * max(w, h))))
    c = np.mean(np.array(quad), axis=0)
    out = []
    for i in range(4):
        p, q = np.array(quad[i]), np.array(quad[(i + 1) % 4])
        vals = []
        for t in np.linspace(0.12, 0.88, 14):
            pt = p + (q - p) * t
            d = q - p
            n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))      # perpendicular to the side
            if np.dot(n, pt - c) < 0:
                n = -n                                                   # pointing out of the card
            outp = pt + n * step
            if not (0 <= outp[0] < w and 0 <= outp[1] < h):
                continue
            row = []
            for k in INSIDE_STEPS:                                       # a thin border (a yellow rim 12 px wide) is sampled closer in as well as at the full step
                ins = pt - n * max(4.0, step * k)
                if 0 <= ins[0] < w and 0 <= ins[1] < h:
                    row.append(float(np.abs(a[int(ins[1]), int(ins[0])] - a[int(outp[1]), int(outp[0])]).sum()))
            if row:
                vals.append(row)
        if vals:
            v = np.array(vals)                                           # (points, distances): the median over the points, at each distance; the side keeps its best distance
            out.append(float(np.max(np.median(v, axis=0))))
        else:
            out.append(0.0)
    return out


TRUST_SIDE_SHARE = 0.70              # a side counts as "on a real edge" when this share of its sample points agree on one straight line
TRUST_SIDES = 3                      # ... and the shape is trusted when at least this many of its 4 sides are (a glare patch may hide one)
TRUST_STEP = 45.0                    # (kept for the docs: the step size now lives in card_lines.STEP)



def edge_support(img, quad, step=None):
    """For each side of the found shape: the share (0..1) of 28 sample points that agree on ONE straight line.
    At every point we list the colour steps found across the side (a card edge, a sleeve edge, ...), then look for the straight
    line that the most points have a step on. A real card or sleeve outline gives a line with nearly every point on it, even when
    the card is tilted or the sleeve adds a second parallel edge. A shape cut through artwork, a hand or a playmat gives scattered
    steps and no line that most points share."""
    a = card_lines.blurred(img)
    h, w = a.shape[:2]
    reach = max(14, int(0.02 * max(w, h)))
    c = np.mean(np.array(quad), axis=0)
    ts = np.linspace(0.1, 0.9, 28)
    m = 0.012
    shares = []
    for i in range(4):
        p, q = np.array(quad[i]), np.array(quad[(i + 1) % 4])
        d = q - p
        # a side lying along the photo's border is the card running off the frame: there is no edge to see, and the
        # "all four corners must show" message handles it
        on_border = sum(1 for t in ts if not (m * w < (p + d * t)[0] < (1 - m) * w and m * h < (p + d * t)[1] < (1 - m) * h))
        if on_border >= 0.7 * len(ts):
            shares.append(1.0)
            continue
        shares.append(card_lines.side_line(a, p, q, c, reach, ts, step=step)[0])
    return shares


def card_edges_found(img, quad):
    return sum(1 for s in edge_support(img, quad) if s >= TRUST_SIDE_SHARE) >= TRUST_SIDES


STRICT_SIDE_SHARE = 0.92             # the line finder's shape: its four sides must average at least this well on a straight edge ...
STRICT_SIDE_MIN = 0.80               # ... and none may be below this
STRICT_SKEW = 0.70                   # ... be card-shaped (opposite sides alike) ...
LEVEL_STRICT_SKEW = 0.70             # "Level it for me" on: a tilted card is still a card (limits found by tilt_bench.py, see docs/learning/grading.md)
LEVEL_STRICT_ASPECT_TOL = 0.06
STRICT_ASPECT_TOL = 0.10             # ... and 63:88 within this much (perspective included)


def _card_shaped(quad):
    """Opposite sides alike and 63:88 within the line finder's tolerance (perspective included)."""
    tl, tr, br, bl = quad
    top, bot, lef, rig = _len(tl, tr), _len(bl, br), _len(tl, bl), _len(tr, br)
    if (top + bot) > (lef + rig):
        top, bot, lef, rig = lef, rig, top, bot
    skew = min(min(top, bot) / max(top, bot), min(lef, rig) / max(lef, rig))
    aspect = ((lef + rig) / 2) / max(1.0, (top + bot) / 2)
    return skew >= STRICT_SKEW and abs(aspect / ASPECT - 1) <= STRICT_ASPECT_TOL



def _aspect_error(top, bot, lef, rig):
    """How far (as a ratio - 1) the shape's height/width is from a 63:88 card once the foreshortening of a TILT is allowed for. A card tilted about
    its vertical axis looks narrower (aspect up), about its horizontal axis shorter (aspect down); the unequal opposite sides say which. Fitted on
    tilt_bench.py: factor = 1 + 0.3 x (1 - left/right ratio) - 0.25 x (1 - top/bottom ratio). A shape that stopped on a printed line inside the
    card (too short) does not fit any tilt and keeps its error."""
    sx = min(top, bot) / max(top, bot)
    sy = min(lef, rig) / max(lef, rig)
    aspect = ((lef + rig) / 2) / max(1.0, (top + bot) / 2)
    factor = 1 + 0.3 * (1 - sy) - 0.25 * (1 - sx)
    return aspect / (ASPECT * factor) - 1


def _shape_ok(quad, level=False):
    """Is the shape card-shaped (opposite sides alike, 63:88 once a tilt is allowed for when `level`)?"""
    tl, tr, br, bl = quad
    top, bot, lef, rig = _len(tl, tr), _len(bl, br), _len(tl, bl), _len(tr, br)
    if (top + bot) > (lef + rig):
        top, bot, lef, rig = lef, rig, top, bot
    skew = min(min(top, bot) / max(top, bot), min(lef, rig) / max(lef, rig))
    aspect = ((lef + rig) / 2) / max(1.0, (top + bot) / 2)
    if level:
        return skew >= LEVEL_STRICT_SKEW and abs(_aspect_error(top, bot, lef, rig)) <= LEVEL_STRICT_ASPECT_TOL
    return skew >= STRICT_SKEW and abs(aspect / ASPECT - 1) <= STRICT_ASPECT_TOL


def _line_shape_ok(img, quad, level=False, completed=False):
    if not _shape_ok(quad, level):
        return False
    if table_cuts_short(img, quad) >= BG_BEYOND_MAX:                               # card (not table) just outside a side: the shape stops inside the card
        return False
    sup = edge_support(img, quad, GROW_STEP if completed else None)       # (a side that was found as a faint edge is measured as one)
    side_min, side_share = (COMPLETE_SHARE, COMPLETE_MEAN) if completed else (STRICT_SIDE_MIN, STRICT_SIDE_SHARE)   # (a side put where 63:88 says it must be, found on a faint edge, gets a little less)
    if min(sup) < side_min or float(np.mean(sup)) < side_share:        # one side may be a little weaker (a shadow edge across it)
        # ... or a damaged side (a worn, chipped yellow border against a light table is a weak line) when the TABLE itself ends on the outline on every side
        if not (min(sup) >= BG_WEAK_SIDE and (bg_verified(img, quad) or blue_edge_verified(img, quad))):
            return False
    return not _edge_continues(img, quad) and not _inner_frame(img, quad)


CONTINUE_SHARE = 0.70                # beyond a corner, the same straight edge continuing on this share of its points = the shape stops too early
CONTINUE_FROM, CONTINUE_TO = 0.06, 0.20   # ... looked for from 6% to 20% of the side's length past each end


def _edge_continues(img, quad):
    """Does any side of the shape carry on in a straight line past its corner? Then the shape stops short of the card's real corner (it
    ended on a printed line inside the card) and must not be trusted. A real card's edge ends at its corner; there is table beyond."""
    a = card_lines.blurred(img)
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        for a0, b0 in ((p - d * CONTINUE_TO, p - d * CONTINUE_FROM), (e + d * CONTINUE_FROM, e + d * CONTINUE_TO)):
            share, base, slope, _ = card_lines.side_line(a, a0, b0, c, 6)
            if share >= CONTINUE_SHARE and abs(base) <= 3 and abs(slope) <= 4:
                return True
    return False


INNER_FRAME_SIDES = 2                # reject the shape when this many sides have another straight edge just outside them
INNER_FRAME_SHARE = 0.60
OUTSIDE_STEPS = (0.04, 0.07, 0.11, 0.16, 0.22, 0.30, 0.40, 0.50)       # how far out to look, as a share of the card's size across that side


def _inner_frame(img, quad, sides=None):
    """Is this shape probably the art box or another frame INSIDE the card? Then the card's own edge is another straight line a
    little further out, on most sides. A card on a playmat or table has nothing like that outside it."""
    a = card_lines.blurred(img)
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    wd = (_len(q[0], q[1]) + _len(q[3], q[2])) / 2
    ht = (_len(q[0], q[3]) + _len(q[1], q[2])) / 2
    out = 0
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n
        across = ht if abs(n[0]) > abs(n[1]) else wd
        best = max(card_lines.side_line(a, p + n * f * across, e + n * f * across, c, 8)[0] for f in OUTSIDE_STEPS)
        out += best >= INNER_FRAME_SHARE
    return out >= (sides or INNER_FRAME_SIDES)


GROW_STEP = 12.0                     # R+G+B step that counts as an edge when looking for a card's faint OUTER edge (silver or white rim on a light table; table noise is 1 to 3)
GROW_SHARE = 0.85                    # a side moves outwards only when this share of its points agree on one straight faint edge
GROW_REACH = 0.07                    # ... at most this far (share of the card's size across that side)
GROW_ASPECT_GAIN = 0.004             # ... and only when the shape gets closer to 63:88 by this much (or was not card-shaped): a shadow edge does not do that


def _aspect_dev(quad):
    tl, tr, br, bl = quad
    top, bot, lef, rig = _len(tl, tr), _len(bl, br), _len(tl, bl), _len(tr, br)
    if (top + bot) > (lef + rig):
        top, bot, lef, rig = lef, rig, top, bot
    return abs(((lef + rig) / 2) / max(1.0, (top + bot) / 2) / ASPECT - 1)


def _grow_outward(img, quad):
    """The outline sits on a printed line just inside the card (a dark art box inside a silver or white rim: the rim against a light table is a
    faint step). Move every side that has a clear faint straight edge a little further OUT to it, then take the new corners. Used only when the
    result is closer to 63:88 than the shape it came from. -> new quad or None."""
    a = card_lines.blurred(img)
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    wd = (_len(q[0], q[1]) + _len(q[3], q[2])) / 2
    ht = (_len(q[0], q[3]) + _len(q[1], q[2])) / 2
    lines, moved = [], False
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n
        across = ht if abs(n[0]) > abs(n[1]) else wd
        reach = int(GROW_REACH * across)
        line = (p, e)
        if reach >= 6:
            share, base, slope, nn = card_lines.side_line(a, p, e, c, reach, step=GROW_STEP, lo=4, nearest=True)
            if share >= GROW_SHARE and base >= 4:
                line = (p + nn * (base - slope * 0.5), e + nn * (base + slope * 0.5))
                moved = True
        lines.append(line)
    if not moved:
        return None
    out = card_lines.corners_from_lines(lines, None)
    if out is None or _aspect_dev(out) > _aspect_dev(quad) - GROW_ASPECT_GAIN and _shape_ok(quad):
        return None
    return out


COMPLETE_SHARE = 0.72                # a side put where 63:88 says it should be is kept when this share of its points sit on a straight edge (faint steps count)
COMPLETE_MEAN = 0.85                 # ... and the four sides together at least this well on straight edges
COMPLETE_REACH = 0.04                # ... looked for this far either side of the predicted place (share of the card's size across that side)


def _complete_side(img, quad, any_side=False):
    """The outline has three sides on real straight edges and one that is not (it ran along a printed line, or stops short). A card is 63:88,
    so the missing side has only two possible places: the strong sides fix the card's width, so the far side is one card-length away (or, for a
    card lying the other way round, one card-width). Each place is looked at; a side is kept only where a real straight edge (a faint one counts)
    sits on it. `any_side`: every side is tried as the wrong one (a printed line can be as straight as the card's edge, so the weak side is not
    always the bad one). -> list of quads."""
    sup = edge_support(img, quad)
    if any_side:
        found = []
        for w in range(4):
            if min(sup[i] for i in range(4) if i != w) >= STRICT_SIDE_MIN:
                found += _complete_one(img, quad, w)
        return found
    w = int(np.argmin(sup))
    if sup[w] >= STRICT_SIDE_MIN or min(sup[i] for i in range(4) if i != w) < STRICT_SIDE_MIN:
        return []
    return _complete_one(img, quad, w)


def _complete_one(img, quad, w):
    q = np.array(quad, dtype=np.float64)
    o, b_ = (w + 2) % 4, (w + 3) % 4
    along = _len(q[o], q[(o + 1) % 4])                              # the strong far side fixes the width
    cur = _len(q[w], q[b_])                                          # distance across now (side b runs from the far side to the weak one)
    ub = (q[w] - q[b_]) / max(1e-6, _len(q[w], q[b_]))              # from the far side towards the weak side, along side b
    ua = (q[(w + 1) % 4] - q[(w + 2) % 4]) / max(1e-6, _len(q[(w + 1) % 4], q[(w + 2) % 4]))
    arr = card_lines.blurred(img)
    c = q.mean(axis=0)
    found = []
    for target in (along * ASPECT, along / ASPECT):
        if abs(target - cur) < 0.012 * target:                       # already that size: nothing to complete
            continue
        nw0, nw1 = q[b_] + ub * target, q[(w + 2) % 4] + ua * target
        reach = max(6, int(COMPLETE_REACH * target))
        share, base, slope, nn = card_lines.side_line(arr, nw0, nw1, c, reach, step=GROW_STEP)
        if share < COMPLETE_SHARE:
            continue
        lines = [(q[i], q[(i + 1) % 4]) for i in range(4)]
        lines[w] = (nw0 + nn * (base - slope * 0.5), nw1 + nn * (base + slope * 0.5))
        out = card_lines.corners_from_lines(lines, None)
        if out is not None:
            ref = card_lines.refine_quad(img, [tuple(x) for x in out])          # (the sides kept from the old shape are fitted again, now that the corners are right ...)
            rl = [(np.array(ref[i]), np.array(ref[(i + 1) % 4])) for i in range(4)]
            rl[w] = lines[w]                                                       # ... but the side that was put in place stays on the faint edge that was found there
            fixed = card_lines.corners_from_lines(rl, None)
            found.append(fixed if fixed is not None else out)
    return found


def _area(q):
    return 0.5 * abs(sum(q[i][0] * q[(i + 1) % 4][1] - q[(i + 1) % 4][0] * q[i][1] for i in range(4)))


def _inside(inner, outer, slack):
    """Is every corner of `inner` inside the quad `outer` (grown by `slack` px)?"""
    c = np.mean(np.array(outer), axis=0)
    o = [np.array(c + (np.array(p) - c) * (1 + slack)) for p in outer]
    sign = None
    for pt in inner:
        for i in range(4):
            a, b = o[i], o[(i + 1) % 4]
            cr = (b[0] - a[0]) * (pt[1] - a[1]) - (b[1] - a[1]) * (pt[0] - a[0])
            if sign is None:
                sign = 1 if cr >= 0 else -1
            if cr * sign < 0:
                return False
    return True


DARK_MEAN = 70.0                     # a photo whose average brightness is below this (0..255) is "dark": the finder also tries a tone-stretched copy


def _is_dark(img):
    return float(np.asarray(img.resize((64, 64)).convert("L"), dtype=np.float32).mean()) < DARK_MEAN


def _stretch(img):
    """Brighten the dark tones (gamma 0.5 after scaling the 99.5th percentile to white) so a dark blue border can be told from a black table."""
    a = np.asarray(img, dtype=np.float32)
    top = max(60.0, float(np.percentile(a, 99.5)))
    out = Image.fromarray((np.clip(a / top, 0, 1) ** 0.5 * 255).astype(np.uint8))
    out._brightened = True                                            # (the table fit is not used on these: the gain makes the table noisy)
    return out


BG_SMALL = 220                       # the background-fit finder works on a copy with this long side
BG_RING = 0.07                       # share of the photo (each side) taken as table for the background fit
BG_STEP = 60.0                       # R+G+B distance from the fitted table that counts as "not table"
BG_BEYOND_MAX = 0.30                 # an outline with this much non-table just outside one of its sides cuts the card short: never trusted
BG_OPEN = 9                          # px (on the small copy): bands thinner than this are not the card
BG_MIN_AREA, BG_MAX_AREA = 0.08, 0.92


def _hull(points):
    pts = sorted(set(map(tuple, points)))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def _min_rect(points):
    """Smallest-area rotated rectangle around the points: [TL, TR, BR, BL] (brute force over the hull's edge directions)."""
    hull = np.array(_hull(points), dtype=np.float64)
    if len(hull) < 3:
        return None
    best = None
    for i in range(len(hull)):
        d = hull[(i + 1) % len(hull)] - hull[i]
        n = np.hypot(*d)
        if n < 1e-6:
            continue
        u = d / n
        v = np.array([-u[1], u[0]])
        a, b = hull @ u, hull @ v
        area = (a.max() - a.min()) * (b.max() - b.min())
        if best is None or area < best[0]:
            best = (area, u, v, a.min(), a.max(), b.min(), b.max())
    _, u, v, a0, a1, b0, b1 = best
    box = [u * a0 + v * b0, u * a1 + v * b0, u * a1 + v * b1, u * a0 + v * b1]
    box.sort(key=lambda p: p[1])
    top = sorted(box[:2], key=lambda p: p[0])
    bot = sorted(box[2:], key=lambda p: p[0])
    return [tuple(top[0]), tuple(top[1]), tuple(bot[1]), tuple(bot[0])]


def _bg_model(img):
    """The table as a smooth surface: a quadratic in x and y per colour channel, fitted to a ring round the photo (the card is never in the ring).
    Cached on the image. -> (coef 3 x 6, dev on the small copy, k small/photo, sw, sh) or None when the ring is not a plain table."""
    cached = getattr(img, "_bgm", False)
    if cached is not False:
        return cached
    w0, h0 = img.size
    k = BG_SMALL / max(w0, h0)
    sw, sh = max(8, int(round(w0 * k))), max(8, int(round(h0 * k)))
    a = np.asarray(img.resize((sw, sh), Image.BILINEAR).convert("RGB"), dtype=np.float64)
    yy, xx = np.mgrid[:sh, :sw]
    ring = (xx < BG_RING * sw) | (xx >= (1 - BG_RING) * sw) | (yy < BG_RING * sh) | (yy >= (1 - BG_RING) * sh)
    basis = _bg_basis(xx / sw, yy / sh)
    keep = ring.copy()
    fit = np.zeros_like(a)
    coefs = np.zeros((3, 6))
    res = None
    for _ in range(3):
        for c in range(3):
            coef, *_ = np.linalg.lstsq(basis[keep], a[..., c][keep], rcond=None)
            coefs[c] = coef
            fit[..., c] = basis @ coef
        dev = np.abs(a - fit).sum(axis=2)
        mad = float(np.median(dev[ring])) + 1e-6
        keep = ring & (dev < max(3 * mad, 18.0))
        if keep.sum() < 50:
            break
    else:
        dev_ = np.abs(a - fit).sum(axis=2)
        res = (coefs, dev_, k, sw, sh, float(np.percentile(dev_[ring], 95)))
    try:
        img._bgm = res
    except AttributeError:
        pass
    return res


def _bg_basis(u, v):
    """u, v = position as a share of the photo's width / height (any shape)."""
    x, y = (np.asarray(u, dtype=np.float64) - 0.5) * 2, (np.asarray(v, dtype=np.float64) - 0.5) * 2
    return np.stack([np.ones_like(x), x, y, x * x, x * y, y * y], axis=-1)


def _bg_dev_at(img, pts):
    """How far (R+G+B) the photo's pixels at `pts` (an n x 2 array of photo px) are from the fitted table, at full resolution. None without a table fit."""
    m = _bg_model(img)
    if m is None:
        return None
    arr = getattr(img, "_arr", None)
    if arr is None:
        arr = np.asarray(img.convert("RGB"), dtype=np.float32)
        try:
            img._arr = arr
        except AttributeError:
            pass
    h, w = arr.shape[:2]
    pts = np.asarray(pts, dtype=np.float64)
    xs = np.clip(np.rint(pts[:, 0]).astype(int), 0, w - 1)
    ys = np.clip(np.rint(pts[:, 1]).astype(int), 0, h - 1)
    basis = _bg_basis(pts[:, 0] / w, pts[:, 1] / h)
    fit = basis @ m[0].T                                                 # n x 3
    return np.abs(arr[ys, xs] - fit).sum(axis=1)


BG_PLAIN_P95 = 80.0                  # the table ring is "plain" when 95 % of it is within this of the fitted surface (owner photos on plain tables: 16 to 62; a playmat 98; random lines 230+)


def table_cuts_short(img, quad):
    """Share (0..1) of the points just outside the worst side of the outline that are NOT table: high = the outline stops inside the card. 0 when the
    photo has no plain table to compare with (then this says nothing)."""
    m = _bg_model(img)
    if m is None or m[5] > BG_PLAIN_P95 or getattr(img, "_brightened", False):
        return 0.0
    shares = _table_beyond(quad, m[1], m[2], per_side=True)
    # A side whose outside is smooth (lit floor, a soft shadow: almost no texture) and that sits on a clean straight edge is not "card just outside":
    # the fitted table is only wrong there. Printed art or a card border outside a side is textured or ends in a step (checked by sides_inside_border).
    if max(shares) >= BG_BEYOND_MAX:
        sup = edge_support(img, quad)
        tex = _outside_texture(img, quad)
        shares = [0.0 if (tex[i] < SMOOTH_TEXTURE and sup[i] >= 0.95) else sh_ for i, sh_ in enumerate(shares)]
    return max(shares)


SMOOTH_TEXTURE = 3.0                 # mean gradient 14 to 40 px outside a side: lit floor and soft shadow 0.5 to 2.5, art inside the card 5 to 10 (owner photos)


def _outside_texture(img, quad, lo=14, hi=40):
    a = np.asarray(img.convert("L"), dtype=np.float32)
    gy, gx = np.gradient(a)
    gm = np.hypot(gx, gy)
    out = []
    for p, e, nn in _sides(quad):
        d = e - p
        vals = []
        for t in np.linspace(0.1, 0.9, 30):
            for o in np.linspace(lo, hi, 8):
                x, y = p + d * t + nn * o
                if 0 <= x < a.shape[1] and 0 <= y < a.shape[0]:
                    vals.append(gm[int(y), int(x)])
        out.append(float(np.mean(vals)) if vals else 99.0)
    return out


def _sides(quad):
    """(start, end, outward normal) of each of the four sides."""
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    out = []
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n
        out.append((p, e, n))
    return out


BG_SUPPORT_MIN = 0.80                # a side is "verified by the table" when this share of its points have table just outside and card just inside
BG_SUPPORT_SIDES = 3
BG_LINE_TOL = 4.0                    # px: a step point is on the side's line when this close
BG_LINE_SHARE = 0.50                 # a side needs this share of its points on one line (the result is then checked against the table on every side)
BG_SNAP_REACH = 90                   # px: how far from the rough outline the card's real edge is looked for
BG_NEAR = (6, 16)                    # px outside / inside the outline where the table / the card must be seen


def bg_support(img, quad):
    """For each side of the outline: the share of 25 points where, 6 to 16 px OUTSIDE, the photo is the fitted table, and 6 to 16 px INSIDE it is not.
    That is the card's own outline measured against the table (not against a printed line inside the card), so a shape that cuts the card short,
    sits inside the artwork or is wider than the card scores near 0. -> 4 shares, or None when the photo has no plain table to compare with."""
    m = _bg_model(img)
    if m is None or m[5] > BG_PLAIN_P95 or getattr(img, "_brightened", False):
        return None
    shares = []
    offs = np.linspace(BG_NEAR[0], BG_NEAR[1], 3)
    for p, e, n in _sides(quad):
        d = e - p
        good = 0
        ts = np.linspace(0.1, 0.9, 25)
        pts = [p + d * t + n * o for t in ts for o in np.concatenate([offs, -offs])]
        dv = _bg_dev_at(img, np.array(pts)).reshape(len(ts), 6)
        out_ok = (dv[:, :3] <= BG_STEP).sum(axis=1) >= 2
        in_ok = (dv[:, 3:] > BG_STEP).sum(axis=1) >= 2
        shares.append(float(np.mean(out_ok & in_ok)))
    return shares


BG_WEAK_SIDE = 0.60                  # the weakest line-supported side that the table check may rescue


def bg_verified_all(img, quad):
    """All four sides verified by the table (a plain table only)."""
    sup = bg_support(img, quad)
    return sup is not None and min(sup) >= BG_SUPPORT_MIN


def bg_verified(img, quad):
    sup = bg_support(img, quad)
    return sup is not None and sum(1 for v in sup if v >= BG_SUPPORT_MIN) >= BG_SUPPORT_SIDES


def edges_trusted(img, quad):
    """The outline sits on real edges: straight lines found along it (card_edges_found), or the table itself ends there on every side but a damaged one."""
    return card_edges_found(img, quad) or bg_verified(img, quad) or _stepped_edge(img, quad) or blue_edge_verified(img, quad)


def _stepped_edge(img, quad):
    """The outline was put on a back's outer edge by measuring where its blue border ends and the table starts (_step_out_to_edge): that measurement is the proof."""
    st = getattr(img, "_stepped", None)
    return st is not None and float(np.abs(np.asarray(st) - np.asarray(quad)).max()) < 2.0


def _line_fit(ts, vs):
    """The straight line v = a + b t that most points lie within BG_LINE_TOL px of (every pair of points is tried, so a few stray points cannot pull it
    away), then refitted on those points. -> (a, b, share of points on it) or None."""
    ts, vs = np.asarray(ts, float), np.asarray(vs, float)
    n = len(ts)
    if n < 4:
        return None
    best_keep, best_n = None, 0
    for i in range(n):
        for j in range(i + 1, n):
            if abs(ts[j] - ts[i]) < 1e-6:
                continue
            b = (vs[j] - vs[i]) / (ts[j] - ts[i])
            keep = np.abs(vs - (vs[i] + b * (ts - ts[i]))) <= BG_LINE_TOL
            if keep.sum() > best_n:
                best_keep, best_n = keep, int(keep.sum())
    if best_keep is None or best_n < 4:
        return None
    b, a = np.polyfit(ts[best_keep], vs[best_keep], 1)
    keep = np.abs(vs - (a + b * ts)) <= BG_LINE_TOL
    return float(a), float(b), float(keep.mean())


def _bgfit_snap(img, hint):
    """Put the rough table-fit outline exactly on the card's edge, side by side: along 31 lines across each side, find where the photo stops
    being table (table outside, not table inside, within BG_SNAP_REACH px), fit a straight line through those steps (the damaged ends of a side are left out)
    and meet the neighbouring lines. A side with no straight edge (fewer than half of its points on one line) gives None."""
    lines = []
    for p, e, n in _sides(hint):
        d = e - p
        length = float(np.hypot(*d))
        ts = np.linspace(0.12, 0.88, 31)
        offs = np.arange(-BG_SNAP_REACH, BG_SNAP_REACH + 1)
        pts = np.array([p + d * t + n * o for t in ts for o in offs])
        dv = _bg_dev_at(img, pts)
        if dv is None:
            return None
        dv = dv.reshape(len(ts), len(offs))
        tt, vv = [], []
        for row, t in zip(dv, ts):
            card = row > BG_STEP
            best = None
            for j in range(5, len(offs) - 9):                           # offs[j] = the last card pixel, table from j+2
                if card[j - 4:j + 1].sum() >= 4 and (~card[j + 2:j + 9]).sum() >= 6:
                    best = j
            if best is not None:
                tt.append(t * length)
                vv.append(float(offs[best]) + 0.5)
        if len(tt) < 14:
            return None
        fit = _line_fit(tt, vv)
        if fit is None or fit[2] < BG_LINE_SHARE:
            return None
        a_, b_, _ = fit
        p0 = p + n * a_
        p1 = p + d * (1.0) + n * (a_ + b_ * length)
        lines.append((p0, p1))
    q = []
    for i in range(4):
        a1, a2 = lines[i - 1]
        b1, b2 = lines[i]
        da, db = a2 - a1, b2 - b1
        den = da[0] * db[1] - da[1] * db[0]
        if abs(den) < 1e-6:
            return None
        t = ((b1[0] - a1[0]) * db[1] - (b1[1] - a1[1]) * db[0]) / den
        q.append(tuple(map(float, a1 + da * t)))
    if max(float(np.hypot(c[0] - h[0], c[1] - h[1])) for c, h in zip(q, hint)) > 120:     # (corner i sits between sides i-1 and i, like the hint's)
        return None
    return q


def _find_card_bgfit(img):
    """A second colour finder for photos where the light falls off (dark corners, a soft glow): the table is fitted as a smooth surface (a
    quadratic in x and y, per colour channel) from a ring around the photo, and the card is the biggest blob that differs from it. The rectangle
    round that blob is only a HINT: the caller puts it on the card's edge and tests it as strictly as any other shape. -> (quad, dev, k) or None."""
    model = _bg_model(img)
    if model is None:
        return None
    _, dev, k, sw, sh, _ = model
    mask = dev > BG_STEP
    # smooth: a 3x3 majority, then label the blobs
    m = mask.astype(np.float32)
    pad = np.pad(m, 1)
    m = sum(pad[i:i + sh, j:j + sw] for i in range(3) for j in range(3)) >= 5
    m = _open_mask(m, BG_OPEN)                                      # a thin dark band (vignette, a shadow) is cut loose from the card
    seen = np.zeros_like(m, dtype=bool)
    best = None
    for sy in range(0, sh, 2):
        for sx in range(0, sw, 2):
            if not m[sy, sx] or seen[sy, sx]:
                continue
            stack, pts = [(sy, sx)], []
            seen[sy, sx] = True
            while stack:
                cy, cx = stack.pop()
                pts.append((cx, cy))
                for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                    if 0 <= ny < sh and 0 <= nx < sw and m[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            if best is None or len(pts) > len(best):
                best = pts
    if best is None or not (BG_MIN_AREA * sw * sh <= len(best) <= BG_MAX_AREA * sw * sh):
        return None
    rect = _min_rect(best)
    if rect is None:
        return None
    return [(float(px) / k, float(py) / k) for px, py in rect], dev, k




def _table_beyond(quad, dev, k, out_px=14, depth=10, per_side=False):
    """Share of the points just OUTSIDE each side of the quad (out_px..out_px+depth px away) that still differ from the fitted table. A real
    outline has table outside every side (low); an outline that cuts the card short has card there (high). -> worst side's share."""
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    sh, sw = dev.shape
    worst = 0.0
    shares = []
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n
        vals = []
        for t in np.linspace(0.1, 0.9, 25):
            for off in np.linspace(out_px, out_px + depth, 3):
                x, y = (p + d * t + n * off) * k
                if 0 <= x < sw and 0 <= y < sh:
                    vals.append(dev[int(y), int(x)] > BG_STEP)
        shares.append(float(np.mean(vals)) if len(vals) >= 20 else 0.0)
        if len(vals) >= 20:
            worst = max(worst, float(np.mean(vals)))
    return shares if per_side else worst


def _find_card_bg(img):
    """The card as the table-fit finder sees it, only when it is verified: card-shaped, table (not card) just outside every side, the table ending
    on its edge on at least three sides, not an inner printed frame, not a shape that stops short of the real corner. -> quad or None."""
    fit = _find_card_bgfit(img)
    if fit is None:
        return None
    hint, dev, kk = fit
    snapped = _bgfit_snap(img, hint)                                  # the table's own edge first, then the nearest printed straight lines
    for q, beyond_max in ([(snapped, BG_BEYOND_MAX)] if snapped else []) + [(card_lines.refine_quad(img, [tuple(x) for x in hint]), BG_BEYOND_MAX / 2)]:
        # (the printed-line route must clear the test with room to spare: a shape that only just passes it passes on one JPEG copy of a photo and fails on the next)
        if _card_shaped(q) and _table_beyond(q, dev, kk) < beyond_max and edges_trusted(img, q) and not _inner_frame(img, q, 1) and not _edge_continues(img, q):
            return q                                                  # (the same trust as the plain-table colour finder's shape)
    return None


def _find_card_on(img, level=False):
    """-> (quad [TL, TR, BR, BL] in image pixels, share of the photo the card covers, touches_edge) or None.
    Two finders: the colour-blob finder (plain tables) and the straight-line finder (card_lines). Every shape that is on a real
    outline counts as a candidate (the line finder's under a stricter test: all four sides on a straight edge, card-shaped, not an
    inner frame). If the candidates are one shape, or nested ones (a card inside its sleeve), the OUTERMOST wins. If there are two
    different shapes that do not contain each other, we cannot know which is the card, so nothing is trusted: the blob result is
    returned unchanged and analyze() answers "edges not found"."""
    blob = _find_card_blob(img)
    w0, h0 = img.size
    cands = []
    if blob is not None and card_edges_found(img, blob[0]) and not _inner_frame(img, blob[0]) and not _edge_continues(img, blob[0]):
        cands.append(([tuple(map(float, p)) for p in blob[0]], blob))
    seen, seen_rel = [], []                                        # shapes that passed the strict test / any test (a relaxed shape differs from a twin by a few px at least)
    relaxed = []                                                   # candidates that passed only a relaxed test (grown, completed, stepped out): see below
    diag = float(np.hypot(w0, h0))
    for _, q in card_lines.candidates(img, keep=8):
        q = card_lines.refine_quad(img, [tuple(x) for x in q])
        # (near-identical rectangles differ by a pixel or two, and one of them can pass the strict test while its twin misses it by a hair:
        # every one is tested; only the ones that PASS are merged)
        grown = _grow_outward(img, q)
        stepped = []
        extra = [y for x in (q, grown) if x is not None for y in _complete_side(img, x)]
        if not any(x is not None and _line_shape_ok(img, x, level, x is grown) for x in (q, grown)) and not any(_line_shape_ok(img, x, level, True) for x in extra):
            extra += [y for y in _complete_side(img, q, any_side=True)]      # nothing passes: a side on a printed line is as straight as a real edge
        for x in (q, grown):                                                   # a back's outline on the INNER edge of its blue border: step out to the real edge
            if x is not None and _shape_ok(x, level) and back_frame_wrong(img, x):
                st = _step_out_to_edge(img, x)
                if st is not None and blue_edge_verified(img, st) and _shape_ok(st, level):
                    stepped.append(st)
        for qq, done in [(q, False), (grown, True)] + [(x, True) for x in extra]:
            if qq is not None and _line_shape_ok(img, qq, level, done):
                if any(np.abs(np.asarray(qq) - s_).max() < (0.008 if done else 0.02) * diag for s_ in (seen_rel if done else seen)):     # the same rectangle as one that already passed
                    continue
                if not done:
                    seen.append(np.asarray(qq))
                seen_rel.append(np.asarray(qq))
                cands.append((qq, None))
                if done:
                    relaxed.append(qq)
        for st in stepped:
            if not any(np.abs(np.asarray(st) - s_).max() < 0.008 * diag for s_ in seen_rel):
                seen_rel.append(np.asarray(st))
                cands.append((st, None))
                relaxed.append(st)
    if relaxed:
        # A shape that passed only because its tests were relaxed must not turn two good readings into "two different cards": it counts when it
        # contains every strictly verified shape (it is the card's real edge outside a printed line), or when nothing strict passed at all.
        strict = [c for c in cands if not any(c[0] is r_ for r_ in relaxed)]
        loose = [c for c in cands if any(c[0] is r_ for r_ in relaxed)]
        cands = strict + [c for c in loose if all(_inside(s_[0], c[0], 0.03) for s_ in strict)] if strict else cands
    if any(c[1] is None for c in cands):
        # The colour blob is a loose finder: a patch of shadow or table can pass its weak edge test on one JPEG copy of a photo and miss it on
        # the next. When the straight-line finder has a card, a blob that is not even card-shaped must not make the two "different shapes".
        cands = [c for c in cands if c[1] is None or _shape_ok(c[0], level)]
    if not cands:
        bgq = _find_card_bg(img)                                      # nothing yet: a table-fit hint, put on the table's own edge and tested as strictly
        if bgq is not None:
            cands.append((bgq, None))
    if not cands:
        return blob
    cands.sort(key=lambda c: -_area(c[0]))
    outer = cands[0]
    slack = 0.06
    for q, _ in cands[1:]:
        if not _inside(q, outer[0], slack):
            return blob if not cands else _ambiguous(blob)
    if outer[1] is not None:
        return outer[1]
    q = outer[0]
    margin = 3
    touches = any(x <= margin or y <= margin or x >= w0 - 1 - margin or y >= h0 - 1 - margin for x, y in q)
    return [(float(x), float(y)) for x, y in q], float(_area(q) / (w0 * h0)), touches


HINT_REACH = 0.12                    # the camera's outline may be this far (share of the photo's diagonal) from the real edges


def hint_quad(hint, size):
    """The camera outline (4 [x, y] fractions of the photo) -> 4 points in photo px, or None when it is not a believable card outline
    (wrong count, not numbers, outside the photo, not a convex quadrilateral, tiny, or not roughly 63:88)."""
    try:
        pts = [(float(x), float(y)) for x, y in hint]
    except (TypeError, ValueError):
        return None
    if len(pts) != 4 or not all(np.isfinite(v) and -0.02 <= v <= 1.02 for p_ in pts for v in p_):
        return None
    w0, h0 = size
    q = [(x * w0, y * h0) for x, y in pts]
    cross = []
    for i in range(4):
        a, b, c = q[i], q[(i + 1) % 4], q[(i + 2) % 4]
        cross.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    if not (all(c > 0 for c in cross) or all(c < 0 for c in cross)):
        return None
    if _area(q) < 0.04 * w0 * h0:
        return None
    return q


def _from_hint(img, hint, level=False):
    """Look for the card near the camera's outline. The hint is only where to look: the shape must still sit on real straight edges and pass the
    SAME strict tests as a shape found without a hint (card-shaped, not an inner frame, not stopping early), and it must stay near the hint.
    -> the same tuple as _find_card_on, or None (then the normal search runs, as if there was no hint)."""
    q0 = hint_quad(hint, img.size)
    if q0 is None:
        return None
    w0, h0 = img.size
    q = card_lines.refine_quad(img, [tuple(map(float, p_)) for p_ in q0])
    diag = float(np.hypot(w0, h0))
    if max(float(np.hypot(a[0] - b[0], a[1] - b[1])) for a, b in zip(q, q0)) > HINT_REACH * diag:
        return None
    if not _line_shape_ok(img, q, level):
        return None
    margin = 3
    touches = any(x <= margin or y <= margin or x >= w0 - 1 - margin or y >= h0 - 1 - margin for x, y in q)
    return [(float(x), float(y)) for x, y in q], float(_area(q) / (w0 * h0)), touches


def find_card(img, level=False, hint=None):
    """find_card on the photo; on a dark photo (a dark blue border on a black table) also on a tone-stretched copy.
    The shape is judged on whichever copy found it; the photo gate and every measurement still use the real photo.
    A shape that turns out to be the inner edge of a BACK's blue border (the blue frame still shows just outside it) is dropped."""
    found = _from_hint(img, hint, level) if hint is not None else None
    if found is None:
        found = _find_card_any(img, level)
    if found is not None and sides_inside_border(img, found[0]):
        found = _border_outer_edge(img, found)                         # a side on an inner line: move it out to the real edge, or refuse
    if found is not None and edges_trusted(img, found[0]):
        big = straighten(img, found[0], MARGIN)
        flat = refine(big)
        side, conf = side_of(flat)
        if side == "back" and conf >= 0.6 and (blue_frame_outside(big) or back_frame_wrong(img, found[0])):
            return _back_outer_edge(img, found[0])
    return found


def _border_outer_edge(img, found):
    """Some side of the outline lies inside the card's border. Step each side out to where the border ends and the table starts (distance from the
    table colour falls to half); the result only counts when no side is inside a border any more. -> the find_card tuple or None."""
    q = _step_out_to_edge(img, found[0], "dist")
    if q is None or sides_inside_border(img, q) or not _shape_ok(q):
        return None
    try:
        img._stepped = [tuple(p_) for p_ in q]
    except AttributeError:
        pass
    w0, h0 = img.size
    touches = any(x <= 3 or y <= 3 or x >= w0 - 4 or y >= h0 - 4 for x, y in q)
    return [(float(x), float(y)) for x, y in q], float(_area(q) / (w0 * h0)), touches


def _back_outer_edge(img, wrong):
    """The outline sits on the inner edge of a back's blue border. Step outward from it to the place where the border ends and the table starts;
    failing that, the table-fit finder. Whatever is returned must itself pass the same back check. -> the find_card tuple or None (retake)."""
    q = _step_out_to_edge(img, wrong)
    if q is not None:
        try:
            img._stepped = [tuple(p_) for p_ in q]
        except AttributeError:
            pass
        w0, h0 = img.size
        touches = any(x <= 3 or y <= 3 or x >= w0 - 4 or y >= h0 - 4 for x, y in q)
        return [(float(x), float(y)) for x, y in q], float(_area(q) / (w0 * h0)), touches
    return _bg_instead(img, wrong)


def _bg_instead(img, wrong):
    """The outline found sits on the inner edge of a back's blue border. Try the table-fit finder, which measures against the table and not against printed lines;
    its answer only counts when it is a different, bigger shape that passes the same checks."""
    q = _find_card_bg(img)
    if q is None or _area(q) <= 1.02 * _area(wrong):
        return None
    big = straighten(img, q, MARGIN)
    flat = refine(big)
    side, conf = side_of(flat)
    if side == "back" and conf >= 0.6 and (blue_frame_outside(big) or back_frame_wrong(img, q)):
        return None
    w0, h0 = img.size
    margin = 3
    touches = any(x <= margin or y <= margin or x >= w0 - 1 - margin or y >= h0 - 1 - margin for x, y in q)
    return [(float(x), float(y)) for x, y in q], float(_area(q) / (w0 * h0)), touches


def _find_card_any(img, level=False):
    if _is_dark(img):
        st = _stretch(img)
        found = _find_card_on(st, level)
        if found is not None and edges_trusted(st, found[0]):
            return found
        return _find_card_on(img, level) if found is None else found       # nothing on the stretched copy: the real photo gets its turn
    return _find_card_on(img, level)


def _ambiguous(blob):
    """Two unrelated card-like shapes: hand back a result that analyze() will not trust."""
    return None


TOO_DARK_P95 = 125.0                 # even the brightest 5 % of the photo is dimmer than this (owner photos on black tables: 144 to 196; half the light: about 80 to 112). Used only when the card was not found or front/back cannot be told
TOO_DARK_TEXT = ("This photo is too dark to read the card's edges and corners. Turn on a light (the phone's flash is fine) or move to a brighter spot, "
                 "keep the card on a plain surface, and retake it.")


def _too_dark_photo(photo):
    """The whole picture is dim: the card's edges and wear cannot be read, whatever the table. Judged on the brightest 5 %, so a black table with a bright card is fine."""
    g_ = np.asarray(photo.resize((160, 160)).convert("L"), dtype=np.float32)
    return float(np.percentile(g_, 95)) < TOO_DARK_P95


MARGIN = 40                          # px of table kept around the straightened card, to find the card's true edge


def straighten(img, quad, margin=0):
    """Flat picture of the card (W x H, plus `margin` px of table on every side). A card photographed sideways is turned upright."""
    tl, tr, br, bl = quad
    if (_len(tl, tr) + _len(bl, br)) > (_len(tl, bl) + _len(tr, br)):   # lying on its side: rotate the corner order
        tl, tr, br, bl = tr, br, bl, tl
    m = margin
    dst = [(m, m), (W + m, m), (W + m, H + m), (m, H + m)]
    co = _perspective_coeffs([tl, tr, br, bl], dst)
    return img.transform((W + 2 * m, H + 2 * m), Image.PERSPECTIVE, co, Image.BICUBIC)


FAR_STEP_MIN = 25.0                  # a card/table step must be at least this many grey levels for its softness to be measured
FAR_BLUR_RATIO = 1.5                 # the far side's outer edge is this many times softer than the near side's (and at least FAR_BLUR_PX wider) = blur
FAR_BLUR_PX = 1.5


def _edge_softness(big, name):
    """(width in flat px of the card/table step on one side, size of the step in grey levels). The outer edge is a sharp step; blur spreads it."""
    a = np.asarray(big.convert("L"), dtype=np.float32)
    hh, ww = a.shape
    m = MARGIN
    if name == "top":
        prof = a[:, m + SKIP:ww - m - SKIP].mean(axis=1)
    elif name == "bottom":
        prof = a[::-1, m + SKIP:ww - m - SKIP].mean(axis=1)
    elif name == "left":
        prof = a[m + SKIP:hh - m - SKIP, :].mean(axis=0)
    else:
        prof = a[m + SKIP:hh - m - SKIP, ::-1].mean(axis=0)
    seg = prof[max(0, m - 14):m + 15]
    d = np.abs(np.diff(seg))
    k = int(np.argmax(d))
    step = float(abs(seg[min(len(seg) - 1, k + 6)] - seg[max(0, k - 5)]))
    return float(step / max(float(d.max()), 1e-6)), step


def far_side_blur(big, quad):
    """Is the far side of a tilted card softer than its near side? Measured on the card's own outer edge (a sharp step in every photo), pair by pair
    (top/bottom, left/right): the side that is shorter in the photo is the far one. -> {"ratio": far width / near width, "far": px, "near": px}
    for the more tilted pair, or None when the step is too faint on either side to say (dark card on a dark table). Flat photos: ratio is about 1."""
    tl, tr, br, bl = quad
    if (_len(tl, tr) + _len(bl, br)) > (_len(tl, bl) + _len(tr, br)):   # sideways: the same corner order as straighten()
        tl, tr, br, bl = tr, br, bl, tl
    top, bot, lef, rig = _len(tl, tr), _len(bl, br), _len(tl, bl), _len(tr, br)
    pairs = []
    for (a, b, na, nb) in ((top, bot, "top", "bottom"), (lef, rig, "left", "right")):
        far, near = (na, nb) if a < b else (nb, na)
        pairs.append((min(a, b) / max(a, b), far, near))
    skew, far, near = min(pairs)
    (fw, fs), (nw, ns) = _edge_softness(big, far), _edge_softness(big, near)
    if min(fs, ns) < FAR_STEP_MIN:
        return None
    return {"ratio": round(fw / max(nw, 0.5), 2), "far": round(fw, 1), "near": round(nw, 1), "blurred": bool(fw / max(nw, 0.5) > FAR_BLUR_RATIO and fw - nw >= FAR_BLUR_PX)}


def _outer_edge(profile, nominal):
    """Where the table ends and the card starts on a profile that begins outside the card (index 0 = outermost px). Sub-pixel.
    The card edge is the STRONGEST step within 28 px of where the found corners say it is: the first small step would be the glow a
    shiny card throws on a dark table, or a shadow."""
    p = np.asarray(profile, dtype=np.float32)
    base = np.median(p[:8], axis=0)
    d = np.convolve(np.abs(p - base).sum(axis=1), np.ones(3) / 3, mode="same")
    step = np.zeros_like(d)
    step[3:-3] = np.abs(d[6:] - d[:-6])                               # change over 6 px
    lo, hi = max(8, int(nominal) - 28), min(len(d) - 5, int(nominal) + 28)
    if hi <= lo:
        return float(nominal)
    i = lo + int(np.argmax(step[lo:hi]))
    if step[i] < 40:
        return float(nominal)
    top = float(np.median(d[i + 3:i + 9])) if i + 9 <= len(d) else float(d[i + 3:].mean())
    half = 0.5 * top                                                  # the edge is where the change is half way (a blurred step)
    j = max(i - 4, 1)
    while j < min(i + 6, len(d) - 1) and d[j] < half:
        j += 1
    frac = (half - d[j - 1]) / max(1e-6, d[j] - d[j - 1])
    pos = j - 1 + min(1.0, max(0.0, frac))
    return pos if abs(pos - nominal) <= 28 else float(nominal)


BLUE_REACH = 28                      # px: a back's real blue edge is looked for at most this far inside the outline
BLUE_TABLE_LUM_MAX = 140.0           # only on a darkish table (average of R,G,B): on a light table the plain step finder is already right, and bare white paper there looks like the table
BLUE_BAND_LUM = 35.0                 # the band between the outline and the blue must be about as dark as the table (or darker: a shadow). Bare white paper is much brighter: it is wear and is never skipped
BLUE_MIN_GAIN = 25.0                 # the blue border must be this much bluer than the table (b minus the mean of r and g) for the blue edge to be trusted
BLUE_MIN_MOVE = 1.5                  # px: smaller moves are noise
BLUE_PARTS = ((0.2, 0.4), (0.4, 0.6), (0.6, 0.8))   # three places along each side; a card that is slightly turned has its edge at a different depth in each
BLUE_STRAIGHT = 3.0                  # px: the three places must lie on one straight line this well, or the side is left as it was


def _blue_start(profile, old):
    """For a BACK: where its blue border really starts on a profile that begins outside the card (index 0 = outermost px), when the outline
    (`old`) sits OUTSIDE it on a dark table: a dark band (the card's own shadow, or the table next to a dark blue border) lies between the
    outline and the blue, and the plain step finder lands on the table-to-shadow step. The band must be as dark as the table or darker: bare
    white paper (worn edge) is brighter, so it is never mistaken for table. Sub-pixel. -> the position, or None to leave the edge where it is."""
    p = np.asarray(profile, dtype=np.float32)
    n = len(p)
    bl = np.convolve(p[:, 2] - (p[:, 0] + p[:, 1]) / 2, np.ones(3) / 3, mode="same")
    lum = p.mean(axis=1)
    table_bl, table_lum = float(np.median(bl[:8])), float(np.median(lum[:8]))
    lo, hi = int(old) + 1, int(old) + BLUE_REACH
    if table_lum > BLUE_TABLE_LUM_MAX or hi + 8 >= n:
        return None
    plateau = float(np.median(bl[int(old) + 16:int(old) + 38])) if int(old) + 38 <= n else float(np.median(bl[int(old) + 16:]))
    if plateau - table_bl < BLUE_MIN_GAIN:
        return None
    half = 0.5 * (plateau + table_bl)
    i = next((j for j in range(lo, hi + 1) if (bl[j:j + 4] >= half).all()), None)
    if i is None or i - old < BLUE_MIN_MOVE:
        return None
    band = lum[int(old) + 1:i]
    if band.size and float(np.percentile(band, 80)) > table_lum + BLUE_BAND_LUM:        # something bright (paper) lies there: not table, never skipped
        return None
    frac = (half - bl[i - 1]) / max(1e-6, bl[i] - bl[i - 1])
    return float(i - 1 + min(1.0, max(0.0, frac)))


def refine_edges(big, back=False):
    """Where the card's real edges are in the oversized flat picture: (left, top, right, bottom) = px cut off each side. `back`: also look for the
    blue edge of a back (see _blue_start); then the sides that moved are straight lines that may lean (see refine_fit)."""
    fit = refine_fit(big, back)
    bw, bh = big.size
    left, top, right, bottom = (sum(fit[k]) / 2 for k in ("left", "top", "right", "bottom"))
    return left, top, right, bottom


def refine_fit(big, back=False):
    """Per side, where the card's edge is at the start and at the end of the side, in px from that side of the oversized flat picture:
    {"left": (at the top, at the bottom), "top": (at the left, at the right), ...}. Normally both numbers are the same."""
    a = np.asarray(big, dtype=np.float32)
    rows, cols = slice(int(H * 0.25) + MARGIN, int(H * 0.75) + MARGIN), slice(int(W * 0.25) + MARGIN, int(W * 0.75) + MARGIN)
    n = 2 * MARGIN + 30
    pos = {
        "left": _outer_edge(np.median(a[rows, :n], axis=0), MARGIN),
        "right": _outer_edge(np.median(a[rows, -n:], axis=0)[::-1], MARGIN),
        "top": _outer_edge(np.median(a[:n, cols], axis=1), MARGIN),
        "bottom": _outer_edge(np.median(a[-n:, cols], axis=1)[::-1], MARGIN),
    }
    fit = {k: (v, v) for k, v in pos.items()}
    if not back:
        return fit
    for name in ("left", "right", "top", "bottom"):
        got = []
        for lo, hi in BLUE_PARTS:
            if name in ("left", "right"):
                r = slice(MARGIN + int(H * lo), MARGIN + int(H * hi))
                prof = np.median(a[r, :n], axis=0) if name == "left" else np.median(a[r, -n:], axis=0)[::-1]
            else:
                c = slice(MARGIN + int(W * lo), MARGIN + int(W * hi))
                prof = np.median(a[:n, c], axis=1) if name == "top" else np.median(a[-n:, c], axis=1)[::-1]
            got.append(_blue_start(prof, pos[name]))
        if any(g is None for g in got):                      # the blue edge is not seen the same way at all three places: unsure, leave the side
            continue
        t = np.array([0.3, 0.5, 0.7])
        slope, base = np.polyfit(t, np.array(got), 1)
        if float(np.max(np.abs(np.array(got) - (base + slope * t)))) > BLUE_STRAIGHT or min(base, base + slope) - pos[name] < BLUE_MIN_MOVE:
            continue
        fit[name] = (float(base), float(base + slope))      # at t = 0 and t = 1 along the side
    return fit


def refine(big, back=False):
    """The quad from the photo is a few pixels off, and a card border is only about 22 px wide here, so find the card's real
    edge on each side in the oversized flat picture and cut exactly there. -> W x H card. `back`: a back's blue edge is looked for too (a dark
    shadow outside it on a dark table); a side that is found leaning is cut with a four-corner transform."""
    fit = refine_fit(big, back)
    bw, bh = big.size
    if all(v[0] == v[1] for v in fit.values()):
        left, top, right, bottom = (fit[k][0] for k in ("left", "top", "right", "bottom"))
        return big.transform((W, H), Image.EXTENT, (left, top, bw - right, bh - bottom), Image.BICUBIC)
    # a leaning side: x of the left/right side as a function of y, y of the top/bottom side as a function of x (both in px of `big`)
    def xl(y):
        return fit["left"][0] + (fit["left"][1] - fit["left"][0]) * (y - MARGIN) / H
    def xr(y):
        return bw - (fit["right"][0] + (fit["right"][1] - fit["right"][0]) * (y - MARGIN) / H)
    def yt(x):
        return fit["top"][0] + (fit["top"][1] - fit["top"][0]) * (x - MARGIN) / W
    def yb(x):
        return bh - (fit["bottom"][0] + (fit["bottom"][1] - fit["bottom"][0]) * (x - MARGIN) / W)
    def corner(fx, fy, x, y):
        for _ in range(4):
            x, y = fx(y), fy(x)
        return x, y
    nw = corner(xl, yt, MARGIN, MARGIN)
    sw = corner(xl, yb, MARGIN, MARGIN + H)
    se = corner(xr, yb, MARGIN + W, MARGIN + H)
    ne = corner(xr, yt, MARGIN + W, MARGIN)
    return big.transform((W, H), Image.QUAD, (*nw, *sw, *se, *ne), Image.BICUBIC)


def editor_payload(big, cen, back=False):
    """What the page needs to let the person move the centering lines: the straightened picture WITH a little table round it (so the outer edge
    can be moved), the card's outer edge on each side and the printed border's inner edge (None where it was not measured), all in px of that picture."""
    left, top, right, bottom = refine_edges(big, back)
    bw, bh = big.size
    outer = {"left": round(float(left), 1), "top": round(float(top), 1), "right": round(float(bw - right), 1), "bottom": round(float(bh - bottom), 1)}
    sx, sy = float(outer["right"] - outer["left"]) / W, float(outer["bottom"] - outer["top"]) / H
    wd = (cen or {}).get("widths") or {}
    inner = {}
    for name in ("left", "top", "right", "bottom"):
        w = wd.get(name)
        if w is None:
            inner[name] = None
        elif name == "left":
            inner[name] = round(float(outer["left"] + w * sx), 1)
        elif name == "top":
            inner[name] = round(float(outer["top"] + w * sy), 1)
        elif name == "right":
            inner[name] = round(float(outer["right"] - w * sx), 1)
        else:
            inner[name] = round(float(outer["bottom"] - w * sy), 1)
    buf = io.BytesIO()
    big.convert("RGB").save(buf, "JPEG", quality=82)
    return {"image": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), "size": [bw, bh], "outer": outer, "inner": inner,
            "measured": all(v is not None for v in inner.values())}


# ---------- the photo gate ----------

def sharpness(card):
    g = np.asarray(ImageOps.grayscale(card), dtype=np.float32)
    lap = 4 * g[1:-1, 1:-1] - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    return float(lap.var())


def glare_cells(card):
    """Names of the 3x3 cells with a big blown-out white blob (smooth white, not printed text)."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32) / 255
    v = a.max(axis=2)
    sat = (v - a.min(axis=2)) / np.maximum(v, 1e-3)
    hot = (v > 0.97) & (sat < 0.10)
    out = []
    for r in range(3):
        for c in range(3):
            cell = hot[r * H // 3:(r + 1) * H // 3, c * W // 3:(c + 1) * W // 3]
            if cell.mean() > GLARE_CELL:
                out.append(CELL_NAMES[r][c])
    return out


HOT_BLOB = 5                         # px at half size: a blown-out patch thinner than this is printed white (text, the ball), not flash
HOT_MARGIN = 7                       # px at half size (14 px on the flat card): the halo around a blown-out patch is left out too
HIDE_PART = 0.35                     # a corner tip / an edge strip / a border band with more than this share hidden is "not checked"


def glare_mask(card):
    """Boolean H x W mask of the flat card: flash or glare spots (smooth blown-out white, fat patches only) plus a margin.
    Measurements leave this area out, so glare is never counted as wear and never counted as clean."""
    small = card.resize((W // 2, H // 2)).convert("RGB")
    a = np.asarray(small, dtype=np.float32) / 255
    v = a.max(axis=2)
    sat = (v - a.min(axis=2)) / np.maximum(v, 1e-3)
    hot = ((v > 0.97) & (sat < 0.10)) | ((v > 0.93) & (sat < 0.14))
    m = Image.fromarray((hot * 255).astype(np.uint8))
    m = m.filter(ImageFilter.MinFilter(HOT_BLOB)).filter(ImageFilter.MaxFilter(HOT_BLOB))          # drop thin printed white
    m = m.filter(ImageFilter.MaxFilter(2 * HOT_MARGIN + 1))                                       # margin around what is left
    return np.asarray(m.resize((W, H), Image.NEAREST)) > 0


def _hsv(a):
    a = a / 255.0
    v = a.max(axis=2)
    mn = a.min(axis=2)
    d = v - mn
    sat = d / np.maximum(v, 1e-3)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    h = np.zeros_like(v)
    dd = np.maximum(d, 1e-6)
    h = np.where(v == r, ((g - b) / dd) % 6, h)
    h = np.where(v == g, (b - r) / dd + 2, h)
    h = np.where(v == b, (r - g) / dd + 4, h)
    return h * 60.0, sat, v


def side_of(card):
    """('front' | 'back', confidence 0..1). The Pokemon back is mostly blue, with a red-and-white ball in the middle."""
    a = np.asarray(card.resize((W // 2, H // 2)).convert("RGB"), dtype=np.float32)
    h, s, v = _hsv(a)
    blue = (h > 190) & (h < 260) & (s > 0.35) & (v > 0.25)
    blue_share = float(blue.mean())
    hh, ww = h.shape
    cy, cx = hh // 2, ww // 2
    r = int(ww * 0.20)
    yy, xx = np.ogrid[:hh, :ww]
    disc = (yy - cy) ** 2 + (xx - cx) ** 2 < r * r
    red = ((h < 15) | (h > 340)) & (s > 0.55) & (v > 0.35)
    white = (s < 0.20) & (v > 0.75)
    ball = float(red[disc].mean()) > 0.12 and float(white[disc].mean()) > 0.10
    # the yellow POKEMON logo, upside down at the bottom: orange-yellow in a band near the top AND a band near the bottom. Flash can wash
    # the red out of the ball (then the ball test fails), but the logo stays.
    orange = (h > 25) & (h < 55) & (s > 0.50) & (v > 0.40)
    logo = float(orange[int(hh * 0.12):int(hh * 0.32)].mean()) > 0.04 and float(orange[int(hh * 0.68):int(hh * 0.88)].mean()) > 0.04
    # the printed border of a Pokemon back is blue all the way round (dark or washed blue); fronts have yellow, silver or black borders
    ring = np.zeros((hh, ww), bool)
    ring[int(hh * 0.012):int(hh * 0.045), :] = ring[int(hh * 0.955):int(hh * 0.988), :] = True
    ring[:, int(ww * 0.012):int(ww * 0.045)] = ring[:, int(ww * 0.955):int(ww * 0.988)] = True
    blue_ring = (h > 185) & (h < 265) & (s > 0.35) & (v > 0.2)
    ring_blue = float(blue_ring[ring].mean()) > 0.65
    if ring_blue and blue_share > 0.22 and (logo or ball or float(orange[int(hh * 0.12):int(hh * 0.32)].mean()) > 0.04 or float(orange[int(hh * 0.68):int(hh * 0.88)].mean()) > 0.04):
        return "back", round(0.6 + 0.3 * min(1.0, blue_share / 0.55), 2)
    loose = float(((h > 185) & (h < 270) & (s > 0.12) & (v > 0.15)).mean())     # a dim photo turns the blue grey-blue
    logo_big = float(orange[int(hh * 0.12):int(hh * 0.32)].mean()) > 0.10 and float(orange[int(hh * 0.68):int(hh * 0.88)].mean()) > 0.10
    logo_one = float(orange[int(hh * 0.12):int(hh * 0.32)].mean()) > 0.10 or float(orange[int(hh * 0.68):int(hh * 0.88)].mean()) > 0.10
    if (logo_one or ball) and loose > 0.45:                           # one big logo (a hand shadow can cover the other) on a card that is mostly blue
        return "back", 0.6
    if logo_big and loose > 0.20:                                    # two big POKEMON logos (top and, upside down, bottom) on a bluish card
        return "back", round(0.6 + 0.3 * min(1.0, loose / 0.5), 2)
    if (ball or logo) and blue_share > 0.30:                         # blue field AND the ball or the two logos
        return "back", round(0.6 + 0.4 * min(1.0, blue_share / 0.55), 2)
    if blue_share > 0.40 and not ball:                               # very blue but nothing says front: do not claim "front" firmly
        return "front", 0.5
    return "front", round(0.95 if (blue_share < 0.25 or not ball) else 0.6, 2)


# ---------- measuring ----------

def _step_position(profile, lo, hi, thresh=42.0):
    """Where a 1D colour profile (n x 3, index 0 = outside edge) first leaves the border colour (the colour just inside the edge).
    Returns (position in px, with sub-pixel interpolation, strength) or (None, strength) when it never clearly leaves it."""
    p = np.asarray(profile, dtype=np.float32)
    base = np.median(p[5:11], axis=0)
    d = np.abs(p - base).sum(axis=1)
    d = np.convolve(d, np.ones(3) / 3, mode="same")
    if d[3:9].max() > 35:                                              # not one flat colour at the edge: full-art / no printed border
        return None, float(d[3:9].max())
    start = max(lo, 6)
    if d[start - 1] > thresh:                                          # already off the border colour where the search begins: that is art, not a border (no step to find)
        return None, float(d[start - 1])
    for i in range(start, min(hi, len(d) - 3)):
        if d[i] > thresh and d[i + 1] > thresh and d[i + 2] > thresh:
            frac = (thresh - d[i - 1]) / max(1e-6, d[i] - d[i - 1])
            return float(i - 1 + min(1.0, max(0.0, frac))), float(d[i:i + 3].max())
    return None, float(d[lo:hi].max()) if hi > lo else 0.0


def _median_profile(a, hidden, rows, cols, axis):
    """Median colour profile of a band, ignoring hidden (glare) pixels. -> (profile, share of the band that was hidden)."""
    band = a[rows, cols]
    if hidden is None:
        return np.median(band, axis=axis), 0.0
    hb = hidden[rows, cols]
    share = float(hb.mean())
    if share == 0.0:
        return np.median(band, axis=axis), 0.0
    b = band.copy()
    b[hb] = np.nan
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        prof = np.nanmedian(b, axis=axis)
    if np.isnan(prof).any():                                         # a position with every pixel hidden: borrow its neighbour
        for i in range(len(prof)):
            if np.isnan(prof[i]).any():
                prof[i] = prof[i - 1] if i else np.nan_to_num(prof[i + 1] if i + 1 < len(prof) else 0)
    return prof, share


CENTER_PLACES = 14                   # places along each side where the border width is measured on its own
CENTER_AGREE_PX = 2.5                # ... and the places whose width is within this of the middle value "agree" ...
CENTER_AGREE_SHARE = 0.60            # ... a side is measured only when at least this share of the places agree (and 6 places gave a width)


def _side_width(a, hidden, side, lo, hi, limit):
    """Printed-border width on one side from CENTER_PLACES separate narrow bands along it. -> (width px or None, share of its band hidden by glare).
    The median of the bands is the width only when most bands agree on it; if they do not (a foil border cut short by a light change, a
    step past the art), the side is "not measured" instead of a wrong number."""
    along = (int(H * 0.2), int(H * 0.8)) if side in ("left", "right") else (int(W * 0.2), int(W * 0.8))
    edges = np.linspace(along[0], along[1], CENTER_PLACES + 1).astype(int)
    depth = hi + 8
    widths, hid = [], []
    for i in range(CENTER_PLACES):
        s0, s1 = edges[i], edges[i + 1]
        if side == "left":
            rows, cols, axis, flip = slice(s0, s1), slice(0, depth), 0, False
        elif side == "right":
            rows, cols, axis, flip = slice(s0, s1), slice(W - depth, W), 0, True
        elif side == "top":
            rows, cols, axis, flip = slice(0, depth), slice(s0, s1), 1, False
        else:
            rows, cols, axis, flip = slice(H - depth, H), slice(s0, s1), 1, True
        prof, share = _median_profile(a, hidden, rows, cols, axis)
        hid.append(share)
        if share > HIDE_PART:
            continue
        w, _ = _step_position(prof[::-1] if flip else prof, lo, hi)
        if w is not None and w <= limit:
            widths.append(w)
    hidden_share = float(np.mean(hid)) if hid else 0.0
    if hidden is not None and hidden_share > HIDE_PART:
        return None, hidden_share
    if len(widths) < 6:
        return None, hidden_share
    med = float(np.median(widths))
    agree = [w for w in widths if abs(w - med) <= CENTER_AGREE_PX]
    if len(agree) < CENTER_AGREE_SHARE * CENTER_PLACES:
        return None, hidden_share
    return float(np.median(agree)), hidden_share


def centering(card, hidden=None):
    """Border width on each side (px) -> {'lr': (left share %, right share %), 'tb': (...), 'widths': {...}} or Nones.
    Each side is measured at CENTER_PLACES places and counts only when most of them agree (see _side_width), so a number that is shown
    is a number that repeats. `hidden` = glare mask: hidden pixels are ignored and a mostly hidden side is "not measured"."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    lo_x, hi_x = int(W * 0.015), int(W * 0.14)
    lo_y, hi_y = int(H * 0.015), int(H * 0.12)
    left, hl = _side_width(a, hidden, "left", lo_x, hi_x, W * 0.065)
    right, hr = _side_width(a, hidden, "right", lo_x, hi_x, W * 0.065)
    top, ht = _side_width(a, hidden, "top", lo_y, hi_y, H * 0.065)
    bot, hb = _side_width(a, hidden, "bottom", lo_y, hi_y, H * 0.065)
    covered = {"left": hl, "right": hr, "top": ht, "bottom": hb}
    out = {"widths": {"left": left, "right": right, "top": top, "bottom": bot}, "lr": None, "tb": None,
           "hidden_sides": [n for n, sh in covered.items() if hidden is not None and sh > HIDE_PART]}
    if left is not None and right is not None:
        out["lr"] = (round(100 * left / (left + right)), round(100 * right / (left + right)))
    if top is not None and bot is not None:
        out["tb"] = (round(100 * top / (top + bot)), round(100 * bot / (top + bot)))
    return out


def _chips(patch, base):
    """True where pixels look like whitening: brighter and less coloured than the border colour next to them."""
    h, s, v = _hsv(patch)
    bh, bs, bv = _hsv(np.asarray(base, dtype=np.float32).reshape(1, 1, 3))
    bv, bs = float(bv[0, 0]), float(bs[0, 0])
    return ((v > bv + 0.18) & (s < bs - 0.12)) | ((v > 0.88) & (s < 0.15) & (bv < 0.8))


def _bases(card, widths):
    """The colour of the printed border on each side (median of the band between the wear strip and the artwork)."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    out = {}
    for name, dim in (("top", H), ("bottom", H), ("left", W), ("right", W)):
        wd = widths.get(name) if widths else None
        far = int(min(max(wd - 2 if wd else 18, 12), 30))
        near = EDGE + 2
        if name in ("top", "bottom"):
            band = a[near:far, int(W * 0.3):int(W * 0.7)] if name == "top" else a[H - far:H - near, int(W * 0.3):int(W * 0.7)]
        else:
            band = a[int(H * 0.3):int(H * 0.7), near:far] if name == "left" else a[int(H * 0.3):int(H * 0.7), W - far:W - near]
        out[name] = np.median(band.reshape(-1, 3), axis=0)
    return out


def _local_base(card, name, widths):
    """The border colour next to each position of an edge strip: a running median of the band just inside the strip, so a shadow edge that
    crosses the card (the border gets darker or lighter along the edge) moves the reference with it and is not counted as whitening.
    -> array (n positions along the edge, 3)."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    wd = widths.get(name) if widths else None
    far = int(min(max(wd - 2 if wd else 18, 12), 30))
    near = EDGE + 2
    if name == "top":
        band = a[near:far, SKIP:-SKIP]
    elif name == "bottom":
        band = a[H - far:H - near, SKIP:-SKIP]
    elif name == "left":
        band = a[SKIP:-SKIP, near:far].transpose(1, 0, 2)
    else:
        band = a[SKIP:-SKIP, W - far:W - near].transpose(1, 0, 2)
    per = np.median(band, axis=0)                                     # (n, 3)
    k = 61
    padded = np.pad(per, ((k // 2, k // 2), (0, 0)), mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(padded, k, axis=0)  # (n, 3, k)
    return np.median(win, axis=2)


def _chips_local(patch, base_along, axis):
    """_chips with a border colour that changes along the edge. patch: strip; axis 1 = the edge runs along x (top/bottom), 0 = along y."""
    h, s, v = _hsv(patch)
    bh, bs, bv = _hsv(base_along.reshape(1, -1, 3))
    bv, bs = bv[0], bs[0]
    if axis == 0:                                                     # left/right strips: positions run down the rows
        bv, bs = bv[:, None], bs[:, None]
    else:
        bv, bs = bv[None, :], bs[None, :]
    return ((v > bv + 0.18) & (s < bs - 0.12)) | ((v > 0.88) & (s < 0.15) & (bv < 0.8))


LOST_MIN_GAP = 70.0                  # table colour must differ from the card's border colour by this (sum of RGB steps) to tell "table showing" from "card"
LOST_TABLE_NEAR = 45.0               # a pixel this close to the table colour (and closer to it than to the border colour) is TABLE
CORNER_OPEN = 3                      # a corner's whitened area must be a blob at least this many px across: foil glitter and single speckles are not whitening
EDGE_OPEN = 2


def _open_mask(mask, k):
    """Morphological opening (erode then dilate) of a boolean mask with a k x k square: removes specks thinner than k px."""
    if k <= 1 or mask.shape[0] < k or mask.shape[1] < k:
        return mask
    h, w = mask.shape
    er = np.ones((h - k + 1, w - k + 1), dtype=bool)
    for dy in range(k):
        for dx in range(k):
            er &= mask[dy:dy + h - k + 1, dx:dx + w - k + 1]
    out = np.zeros_like(mask)
    for dy in range(k):
        for dx in range(k):
            out[dy:dy + h - k + 1, dx:dx + w - k + 1] |= er
    return out


def _lost(patch, base, table_colour):
    """Pixels that are TABLE showing where the card should be (peeled or chipped away): close to the table colour and closer to it than to the border
    colour. None of this is claimed when the border looks like the table (a white or silver border on white paper): then it cannot be told."""
    if table_colour is None or float(np.abs(np.asarray(base, dtype=np.float32) - table_colour).sum()) < LOST_MIN_GAP:
        return None
    d_table = np.abs(patch - table_colour).sum(axis=2)
    d_base = np.abs(patch - np.asarray(base, dtype=np.float32)).sum(axis=2)
    return (d_table < LOST_TABLE_NEAR) & (d_table < d_base)


SOLID_BAND_MEDIAN = 35.0             # a printed border is "plain" when, on the median side, half its pixels are within this (sum of RGB) of their typical colour ...
SOLID_BAND_P90 = 130.0               # ... and 90 % within this. 13 of 40 clean reference fronts pass (yellow or other solid borders); foil, silver and full-art fronts do not.
DEVIATION = 90.0                     # a corner or edge pixel this far from the plain border colour is peeled, dirty or missing (table showing)


def border_is_solid(card, widths=None):
    """Does this card have a plain printed border to compare corners and edges with? Every back does (the blue frame). Many fronts do not
    (full art, foil, silver or textured borders): there a peeled corner or dirt cannot be told from the artwork, so it is NOT checked."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    bases = _bases(card, widths)
    med, p90 = [], []
    for name in ("top", "bottom", "left", "right"):
        wd = widths.get(name) if widths else None
        far = int(min(max(wd - 2 if wd else 18, 12), 30))
        near = EDGE + 2
        if name == "top":
            band = a[near:far, int(W * .1):int(W * .9)]
        elif name == "bottom":
            band = a[H - far:H - near, int(W * .1):int(W * .9)]
        elif name == "left":
            band = a[int(H * .1):int(H * .9), near:far]
        else:
            band = a[int(H * .1):int(H * .9), W - far:W - near]
        d = np.abs(band - bases[name]).sum(axis=2)
        med.append(float(np.median(d)))
        p90.append(float(np.percentile(d, 90)))
    return float(np.median(med)) <= SOLID_BAND_MEDIAN and float(np.median(p90)) <= SOLID_BAND_P90


OFFSET_MAX = 4                       # px: at most this many outermost rows of an edge are left out (the first always, more if the outline sits outside the card)
OFFSET_SHARE = 0.8


TABLE_ROW_SHARE = 0.80               # a row along a side is "table" when this share of it is table-like and unlike the border
TABLE_ROW_LUM = 12.0                 # table-like = as dark as the table (average of R,G,B) plus this, or darker (a shadow), and not blue
TABLE_ROW_DARK = 90.0                # ... and never brighter than this (worn paper in shade can be grey, but not this dark)
TABLE_ROW_BLUE = 5.0                 # (a back's own border is blue even when it is dark and unlit: b minus the mean of r and g is 10 to 16 there; a table or its shadow is neutral or warm: under 3)
_SIDE_CORNERS = {"top": ("top left", "top right"), "bottom": ("bottom left", "bottom right"), "left": ("top left", "bottom left"), "right": ("top right", "bottom right")}


def _side_table_lum(table, name):
    """The table's brightness (average of R,G,B) next to a side, from the colours read at its two corners of the oversized picture. None = unknown."""
    if not table:
        return None
    try:
        return float(np.mean([np.mean(table[c]) for c in _SIDE_CORNERS[name]]))
    except (KeyError, TypeError):
        return None


def _edge_offsets(card, widths=None, table=None, sure_back=False):
    """How many of the outermost pixel rows along each side are table, not card (the outline found in the photo can sit 1 or 2 px outside
    the real edge): rows that look 'whitened' along nearly the whole side, counted from the outside. A card with real whitening has it in
    patches, never as a continuous line, so only a continuous line is dropped. -> {side: rows}"""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    bases = _bases(card, widths)
    out = {}
    for name in ("top", "bottom", "left", "right"):
        if name == "top":
            strip, axis = a[:EDGE, SKIP:-SKIP], 1
        elif name == "bottom":
            strip, axis = a[::-1][:EDGE, SKIP:-SKIP], 1
        elif name == "left":
            strip, axis = a[SKIP:-SKIP, :EDGE].transpose(1, 0, 2), 0
        else:
            strip, axis = a[SKIP:-SKIP, ::-1][:, :EDGE].transpose(1, 0, 2), 0
        share = (np.abs(strip - bases[name]).sum(axis=2) > DEVIATION).mean(axis=1)      # per depth row (0 = outermost): how much of it is not border colour
        rows = 1                                                     # the very first row is always a blend of table and card (resampling): never wear
        while rows < OFFSET_MAX and share[rows] > 0.6:
            rows += 1
        if rows < OFFSET_MAX and share[rows] > 0.15:                 # a half-blended row at the boundary
            rows += 1
        # Safety net: a strip along the whole side that looks like the table (as dark as it, or a shadow, and not the card's blue) and not like
        # the border is never wear, however deep it is. Bare white paper is much brighter than a table, so it is not skipped.
        tl = _side_table_lum(table, name)
        if tl is not None and tl <= BLUE_TABLE_LUM_MAX:              # (only on a darkish table: on a light one, bare white paper is the table's colour)
            lum = strip.mean(axis=2)
            blue = strip[..., 2] - (strip[..., 0] + strip[..., 1]) / 2
            # (on a BACK every border pixel is blue: a dark pixel that is not blue is table or shadow, whatever "border colour" the strip's middle gave.
            # On a front a black or dark border is real, so there a table-like row must also differ from the border colour.)
            tab = ((np.abs(strip - bases[name]).sum(axis=2) > DEVIATION) | sure_back) & (lum <= min(tl + TABLE_ROW_LUM, TABLE_ROW_DARK)) & (blue < TABLE_ROW_BLUE)
            tshare = tab.mean(axis=1)
            while rows < EDGE and tshare[rows] >= TABLE_ROW_SHARE:
                rows += 1
        out[name] = rows
    return out


PAPER_SAT = 0.45                     # paper-white: low colour (saturation under this) ...
PAPER_BRIGHT = 150                   # ... bright ...
PAPER_WARM = 10                      # ... and warm or neutral: red at least (blue - 10). Glitter and a lit sheen on blue card stock are lavender (blue ahead), so they do not count.


def _paper_white(a):
    """Pixels that look like bare card paper: peeled or whitened border on a BACK (owner photos: heavily worn backs 20 to 90 % of a corner, clean backs 0 to 11 %)."""
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    return (sat < PAPER_SAT) & (mx > PAPER_BRIGHT) & (a[..., 0] >= a[..., 2] - PAPER_WARM)


def edge_wear(card, widths=None, hidden=None, table=None, sure_back=False):
    """Per edge: share of the edge strip that looks whitened, and where (px along the edge)."""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    bases = _bases(card, widths)
    strips = {
        "top": (a[:EDGE, SKIP:-SKIP], 1),
        "bottom": (a[-EDGE:, SKIP:-SKIP], 1),
        "left": (a[SKIP:-SKIP, :EDGE], 0),
        "right": (a[SKIP:-SKIP, -EDGE:], 0),
    }
    hmasks = {"top": hidden[:EDGE, SKIP:-SKIP] if hidden is not None else None, "bottom": hidden[-EDGE:, SKIP:-SKIP] if hidden is not None else None,
              "left": hidden[SKIP:-SKIP, :EDGE] if hidden is not None else None, "right": hidden[SKIP:-SKIP, -EDGE:] if hidden is not None else None}
    out = {}
    offsets = _edge_offsets(card, widths, table, sure_back)
    # A back ALWAYS has a plain blue frame: when the photo is surely a back, a frame that does not look plain is broken up by wear (white, peeled
    # corners and edges), so it is measured, not skipped. (Glare is hidden before this, and the outline is checked on its outer edge.)
    solid = border_is_solid(card, widths)
    paper = sure_back and not solid                               # (a sure back whose frame does not look plain: only paper-white areas count, see _paper_white)
    for name, (strip, axis) in strips.items():
        if offsets[name] >= EDGE:                                 # the whole strip is table: the outline runs past the card here, nothing of the edge was seen
            out[name] = {"share": None, "spots": [], "hidden": 0.0, "overshoot": True}
            continue
        if not solid and not paper:
            out[name] = {"share": None, "spots": [], "hidden": 0.0, "unreadable": True}   # no plain border to compare with: not checked
            continue
        if paper:
            chips = _paper_white(strip)
        else:
            lb = _local_base(card, name, widths)                      # the border colour next to each position (a shadow moves it)
            bshape = lb.reshape(1, -1, 3) if axis == 1 else lb.reshape(-1, 1, 3)
            chips = np.abs(strip - bshape).sum(axis=2) > DEVIATION    # peeled, dirty, chipped or table showing
        chips = _open_mask(chips, EDGE_OPEN)
        off = offsets[name]
        if off:                                                       # the outline sits `off` px outside the card: that table is not wear
            if name == "top":
                chips[:off] = False
            elif name == "bottom":
                chips[-off:] = False
            elif name == "left":
                chips[:, :off] = False
            else:
                chips[:, -off:] = False
        hm = hmasks[name]
        if hm is not None and hm.any():
            hshare = float(hm.mean())
            if hshare > HIDE_PART:
                out[name] = {"share": None, "spots": [], "hidden": round(hshare, 2)}   # not checked
                continue
            chips = chips & ~hm                                       # hidden pixels count as neither whitened nor clean
            visible = float((~hm).mean())
        else:
            hshare, visible = 0.0, 1.0
        along = chips.mean(axis=0 if axis == 1 else 1)               # per position along the edge
        bad = np.nonzero(along > 0.35)[0]
        spots = []
        if bad.size:
            bad = bad + SKIP
            start = prev = int(bad[0])
            for b in bad[1:].tolist() + [None]:
                if b is None or b > prev + 12:
                    spots.append((start + prev) // 2)
                    if b is not None:
                        start = b
                if b is not None:
                    prev = b
        out[name] = {"share": float(chips.sum() / max(1, chips.size * visible)), "spots": spots[:6], "hidden": round(hshare, 2)}
        if paper:
            out[name]["paper"] = True
    return out


def _inside_rounded_corner(dx, dy, margin=5):
    """True for pixels (dx, dy = px from the two outer edges of a corner) that are on the card, with `margin` px to spare: a fresh card's
    corner is rounded (radius STANDARD_RADIUS), so the square tip is mostly TABLE and must never be counted as wear."""
    r = STANDARD_RADIUS
    cut = (dx < r) & (dy < r)
    return ~cut | (np.hypot(r - dx - 0.5, r - dy - 0.5) <= r - margin)


OVERSHOOT_SHARE = 0.97               # a corner tip that is ALL table-coloured is the outline overshooting the card, not wear (a torn-off tip is never the whole 22 px square)


ENDS = {"top left": (0, 0), "top right": (-1, 0), "bottom left": (0, -1), "bottom right": (-1, -1)}      # where a corner sits on its two edges (first, second): start or end


def corner_wear(card, widths=None, hidden=None, table=None, sure_back=False):
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    bases = _bases(card, widths)
    offsets = _edge_offsets(card, widths, table, sure_back)
    # A back ALWAYS has a plain blue frame: when the photo is surely a back, a frame that does not look plain is broken up by wear (white, peeled
    # corners and edges), so it is measured, not skipped. (Glare is hidden before this, and the outline is checked on its outer edge.)
    solid = border_is_solid(card, widths)
    paper = sure_back and not solid                               # (a sure back whose frame does not look plain: only paper-white areas count, see _paper_white)
    boxes = {"top left": (0, 0, "top", "left"), "top right": (W - CORNER, 0, "top", "right"),
             "bottom left": (0, H - CORNER, "bottom", "left"), "bottom right": (W - CORNER, H - CORNER, "bottom", "right")}
    out = {}
    for name, (x0, y0, e1, e2) in boxes.items():
        patch = a[y0:y0 + CORNER, x0:x0 + CORNER]
        base = (bases[e1] + bases[e2]) / 2
        if offsets[e1] >= EDGE or offsets[e2] >= EDGE:               # a side next to this corner is table all the way in: the corner's own tip cannot be placed
            out[name] = {"share": None, "hidden": 0.0, "overshoot": True}
            continue
        if not solid and not paper:
            out[name] = {"share": None, "hidden": 0.0, "unreadable": True}      # no plain border to compare with: not checked
            continue
        if paper:
            raw = _paper_white(patch)
        else:
            raw = np.abs(patch - base).sum(axis=2) > DEVIATION            # peeled, dirty, whitened or missing (table showing)
            if solid:
                # ... and also different from the border colour NEXT TO this corner: light that falls off toward a corner darkens or brightens the
                # border there (owner photos: AZ's back, bottom right) and that is lighting, not wear. Strong wear is caught first by _paper_white.
                try:
                    lb = (_local_base(card, e1, widths)[ENDS[name][0]] + _local_base(card, e2, widths)[ENDS[name][1]]) / 2
                    raw &= np.abs(patch - lb).sum(axis=2) > DEVIATION
                except Exception:
                    pass
        chips = _open_mask(raw, CORNER_OPEN)
        yy, xx = np.mgrid[:CORNER, :CORNER]                          # only the outermost 22 px square of the corner counts as the "tip"
        dx = xx if x0 == 0 else CORNER - 1 - xx
        dy = yy if y0 == 0 else CORNER - 1 - yy
        sx, sy = max(0, offsets[e2] - 2), max(0, offsets[e1] - 2)     # an outline well outside the card: the rounding starts that much further in (1 or 2 px is the usual blended row)
        tip = (dx - sx < 22) & (dy - sy < 22) & _inside_rounded_corner(dx - sx, dy - sy)
        tip &= (dx >= offsets[e2]) & (dy >= offsets[e1])              # (an outline that sits a little outside the card)
        if hidden is not None:
            hm = hidden[y0:y0 + CORNER, x0:x0 + CORNER]
            hshare = float(hm[tip].mean())
            if hshare > HIDE_PART:
                out[name] = {"share": None, "hidden": round(hshare, 2)}   # not checked
                continue
            keep = tip & ~hm
            out[name] = {"share": float(chips[keep].mean()) if keep.any() else None, "hidden": round(hshare, 2)}
        else:
            out[name] = {"share": float(chips[tip].mean()), "hidden": 0.0}
        v = out[name]
        if paper and v.get("share") is not None:
            v["paper"] = True                                         # measured as bare paper showing (see _paper_white), for the heavy-wear rule
        if v.get("share") is not None and v["share"] >= OVERSHOOT_SHARE:          # the whole tip is table: the outline runs past the card here (a leaning or bent card), not a missing corner
            out[name] = {"share": None, "hidden": v.get("hidden", 0.0), "overshoot": True}
    return out


ROUND_BOX = 80                       # px: square at each corner searched for table showing through the rounded corner
STANDARD_RADIUS = 30                 # px: a fresh card's corner radius on the 630 px wide flat picture (about 3 mm)


def table_colour(big):
    """The table's colour next to each corner: the median of a 14 px square at that corner of the oversized flat picture
    (it is all table out there; light falls off across a photo, so each corner gets its own)."""
    a = np.asarray(big.convert("RGB"), dtype=np.float32)
    k = 14
    return {"top left": np.median(a[:k, :k].reshape(-1, 3), axis=0), "top right": np.median(a[:k, -k:].reshape(-1, 3), axis=0),
            "bottom left": np.median(a[-k:, :k].reshape(-1, 3), axis=0), "bottom right": np.median(a[-k:, -k:].reshape(-1, 3), axis=0)}


def corner_rounding(card, table, widths=None, hidden=None):
    """Per corner: the corner's radius in px, from the table-coloured area cut off by the rounding (a quarter circle of
    radius r leaves r*r*(1-pi/4) outside). Fresh cards read about 30; blunted corners read 45 and more. None where the
    border looks too much like the table to tell the two apart."""
    if table is None:
        return {n: {"radius": None} for n in ("top left", "top right", "bottom left", "bottom right")}
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    bases = _bases(card, widths)
    boxes = {"top left": (0, 0, "top", "left"), "top right": (W - ROUND_BOX, 0, "top", "right"),
             "bottom left": (0, H - ROUND_BOX, "bottom", "left"), "bottom right": (W - ROUND_BOX, H - ROUND_BOX, "bottom", "right")}
    out = {}
    for name, (x0, y0, e1, e2) in boxes.items():
        base = (bases[e1] + bases[e2]) / 2
        tc = table[name] if isinstance(table, dict) else table
        if float(np.abs(base - tc).sum()) < 60:
            out[name] = {"radius": None}
            continue
        if hidden is not None and hidden[y0:y0 + ROUND_BOX, x0:x0 + ROUND_BOX].mean() > 0.02:
            out[name] = {"radius": None}                              # flash on or near this corner: the table/border split is not reliable
            continue
        patch = a[y0:y0 + ROUND_BOX, x0:x0 + ROUND_BOX]
        near_table = np.abs(patch - tc).sum(axis=2) < np.abs(patch - base).sum(axis=2)
        if y0:
            near_table = near_table[::-1]                           # turn every corner into a top-left one
        if x0:
            near_table = near_table[:, ::-1]
        area = 0                                                    # table touching the corner, row by row (artwork that happens to be dark does not count)
        for row in near_table:
            run = int(np.argmin(row)) if not row.all() else ROUND_BOX
            if run == 0:
                break
            area += run
        out[name] = {"radius": round(float(np.sqrt(area / (1 - np.pi / 4))), 1)}
    return out


BACK_PRINT_EDGE = 10.0               # a back's printed artwork (logos, swirls, ball) has edges this strong (grey steps per px, after a 1.5 px blur) ...
BACK_PRINT_KEEPOUT = 19              # ... and nothing within this many px (a box filter size) of a print edge is searched for scratches
BACK_LINE_MIN = 28.0                 # a scratch is a thin line this much lighter than its surroundings (grey levels over a 5 px opening)


def _plain_back_area(card):
    """True where a back is PLAIN blue field, far from any printed edge: only there can a thin light line be told from the print.
    The printed logos, the swirls and the ball are never searched (they carry thousands of thin light lines of their own: the
    owner's near-mint back read 0.065 'scratches' when they were counted)."""
    gimg = ImageOps.grayscale(card).filter(ImageFilter.GaussianBlur(1.5))
    gy, gx = np.gradient(np.asarray(gimg, dtype=np.float32))
    strong = Image.fromarray(((np.hypot(gx, gy) > BACK_PRINT_EDGE) * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(BACK_PRINT_KEEPOUT))
    plain = np.asarray(strong) == 0
    yy, xx = np.ogrid[:H, :W]
    plain &= ((yy - H / 2) ** 2 + (xx - W / 2) ** 2) > (W * 0.27) ** 2          # the Poke Ball
    plain[:30, :] = plain[-30:, :] = plain[:, :30] = plain[:, -30:] = False
    return plain


def surface(card, side, hidden=None):
    """Share of pixels in flat, plain areas that carry a thin light line or spot (scratch, dent). Front: plain areas of the artwork, low
    confidence. Back: only the plain blue field away from the printed artwork; if too little of it is left, the surface is "not checked"
    (share None): a mark that cannot be told from the print is never counted as a scratch."""
    g = ImageOps.grayscale(card)
    if side == "back":
        flat = _plain_back_area(card)
        opened = g.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
        resid = np.asarray(g, dtype=np.float32) - np.asarray(opened, dtype=np.float32)       # a thin LIGHT line sticks out of the opening
        thresh = BACK_LINE_MIN
    else:
        blur = g.filter(ImageFilter.BoxBlur(5))
        resid = np.abs(np.asarray(g, dtype=np.float32) - np.asarray(blur, dtype=np.float32))
        # 'flat' = little natural texture. Residuals are clipped at 6 so a scratch itself does not make its surroundings look busy.
        local = np.asarray(Image.fromarray(np.clip(np.minimum(resid, 6) * 40, 0, 255).astype(np.uint8)).filter(ImageFilter.BoxBlur(14)), dtype=np.float32) / 40
        flat = local < 1.2
        flat[:30, :] = flat[-30:, :] = flat[:, :30] = flat[:, -30:] = False
        thresh = 14
    total_flat = int(flat.sum())
    if hidden is not None:
        flat &= ~hidden                                               # flash area: neither scratches nor clean
    n = int(flat.sum())
    hid = round(1 - n / max(1, total_flat), 2) if hidden is not None else 0.0
    if n < 6000 or (hidden is not None and hid > 0.5):
        return {"share": None, "area": n, "spots": [], "hidden": hid, "plain": round(total_flat / (H * W), 2), "noflat": total_flat == 0}      # noflat: no flat area at all (it reads as 100 % hidden, but nothing was under a bright spot)
    lines = (resid > thresh) & flat
    ys, xs = np.nonzero(lines)
    spots = []
    if ys.size:
        gy, gx = ys // 110, xs // 105
        cells = {}
        for cy, cx in zip(gy.tolist(), gx.tolist()):
            cells[(cy, cx)] = cells.get((cy, cx), 0) + 1
        spots = [(int((cx + 0.5) * 105), int((cy + 0.5) * 110)) for (cy, cx), k in sorted(cells.items(), key=lambda kv: -kv[1])[:4] if k > 25]
    return {"share": float(lines.sum() / n), "area": n, "spots": spots, "hidden": hid, "plain": round(total_flat / (H * W), 2)}


# ---------- the whole thing ----------

NO_EDGES_TEXT = ("I could not find the card's edges in this photo. Put the card on a plain, flat surface that differs in colour from the card's border "
                 "(not in your hand, not in a sleeve or top-loader) with all four corners showing and a little of the surface around every side, "
                 "and retake it from straight above.")


NO_EDGES_DARK_TEXT = ("This photo is too dark to see the card's edges: a dark blue border disappears into a black table. Add more light, or put the "
                      "card on a plain surface that differs in colour from the card's border (for a dark blue back, white or light grey paper, not black and not wood), "
                      "then retake it from straight above.")


DEBUG_STEP = False                   # (prints each side's measurement while stepping out; for looking at a photo by hand)
STEP_LEVEL = 0.5                     # where the blue border has fallen to, between its level (1) and the table (0), counts as its outer edge
FRAME_TABLE_DIFF = 14.0              # a back's blue border still outside the outline: the band just outside is this much bluer than the real table further out
FRAME_TABLE_SIDES = 1               # ONE side still showing blue outside it is enough: every side of a back must be on the outer edge by itself


def _blueness(c):
    return float(c[2] - (c[0] + c[1]) / 2)


FAR_TABLE = (60, 90)                 # units (card px at 630 wide) outside a side where the table's colour is normally read
FAR_TABLE_MIN = 28                   # a close photo has no such room: the farthest pixels it does have are used, when they reach at least this far out


def _frame_bands(img, quad, mid=False, clip=False):
    """Per side of the outline: (colour just inside, colour just outside, colour of the table further out), each the median of a band measured
    in card-sized steps (px scaled by the card's size / 630), along the middle 60 % of the side. None where a band falls outside the photo.
    `mid`: the first band is instead a number pair (lo, hi) or True = (24, 40) OUTSIDE. `clip`: on a close photo, read the table colour as far out as
    the photo goes instead of giving up (without it, a card that fills the photo was never checked at all)."""
    arr = getattr(img, "_arr", None)
    if arr is None:
        arr = np.asarray(img.convert("RGB"), dtype=np.float32)
        try:
            img._arr = arr
        except AttributeError:
            pass
    h, w = arr.shape[:2]
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    wd = (_len(q[0], q[1]) + _len(q[3], q[2])) / 2
    ht = (_len(q[0], q[3]) + _len(q[1], q[2])) / 2
    k = min(wd, ht) / 630.0
    out = []
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n

        def band(lo, hi):
            pts = [p + d * t + n * off * k for t in np.linspace(0.2, 0.8, 25) for off in np.linspace(lo, hi, 5)]
            pts = np.array(pts)
            if (pts[:, 0] < 0).any() or (pts[:, 1] < 0).any() or (pts[:, 0] > w - 2).any() or (pts[:, 1] > h - 2).any():
                return None
            return np.median(arr[pts[:, 1].astype(int), pts[:, 0].astype(int)], axis=0)
        far = band(*FAR_TABLE)
        if far is None and clip:
            far = _farthest_band(arr, p, d, n, k)
        inner = (-14, -4) if not mid else ((24, 40) if mid is True else mid)
        out.append((band(*inner), band(4, 16), far))
    return out


def _farthest_band(arr, p, d, n, k):
    """The table colour of one side when the photo ends before FAR_TABLE: at each of 25 places, the 12 units nearest the photo's edge along the
    outward direction `n`. None when fewer than 15 places reach FAR_TABLE_MIN units out."""
    h, w = arr.shape[:2]
    vals = []
    for t in np.linspace(0.2, 0.8, 25):
        s = p + d * t
        room = FAR_TABLE[1] * k
        for axis, size in ((0, w), (1, h)):
            if n[axis] > 1e-9:
                room = min(room, (size - 2 - s[axis]) / n[axis])
            elif n[axis] < -1e-9:
                room = min(room, s[axis] / -n[axis])
        if room < FAR_TABLE_MIN * k:
            continue
        pts = s + n * np.linspace(room - 12 * k, room, 5)[:, None]
        xs, ys = np.clip(pts[:, 0].astype(int), 0, w - 1), np.clip(pts[:, 1].astype(int), 0, h - 1)
        vals.extend(arr[ys, xs])
    return np.median(vals, axis=0) if len(vals) >= 75 else None


BLUE_EDGE_DROP = 14.0                # blue-ness just inside the outline minus just outside it: the blue border ends here ...
BLUE_EDGE_TABLE = 8.0                # ... and just outside is table (no bluer than the real table further out by more than this)
BLUE_EDGE_SIDES = 3               # sides where the border's own end is seen (all four must also have no blue outside)


def blue_edge_verified(img, quad):
    """A back's navy border against a dark table is a faint line edge. But its BLUENESS ends sharply on the true outer edge. EVERY side is checked by
    itself: just outside the outline must be table (no bluer than the table further out by more than BLUE_EDGE_TABLE: no blue border left outside), and
    on at least BLUE_EDGE_SIDES of the sides the band just inside is clearly bluer than the one just outside (the border's own end is seen). One side
    with blue still outside it is the outline on the artwork's edge: not verified."""
    n = 0
    for i_, o_, t_ in _frame_bands(img, quad):
        if i_ is None or o_ is None or t_ is None:
            return False
        if _blueness(o_) - _blueness(t_) > BLUE_EDGE_TABLE:
            return False
        if _blueness(i_) - _blueness(o_) >= BLUE_EDGE_DROP:
            n += 1
    return n >= BLUE_EDGE_SIDES


def back_frame_wrong(img, quad):
    """For a BACK: does the outline sit on the INNER edge of the blue border? The band just outside the outline is clearly bluer than the real table
    further out on at least FRAME_TABLE_SIDES sides: the border is still there. (The old test compared two bands that can both lie inside a wide blue
    border. A second test, "no blue frame just inside", was tried and dropped: worn backs with white chipped borders and yellow-bordered cards fail it.)
    -> True when the outline is wrong."""
    bands = _frame_bands(img, quad, clip=True)
    far = sum(1 for i_, o_, t_ in bands if o_ is not None and t_ is not None and _blueness(o_) - _blueness(t_) > FRAME_TABLE_DIFF)
    # (the card must really have a blue border: on at least 3 sides the band just inside is clearly bluer than the table. Without that, a bluish
    # patch of a patterned playmat next to a yellow or red card would count as "border still outside")
    blue_in = sum(1 for i_, o_, t_ in bands if i_ is not None and t_ is not None and _blueness(i_) - _blueness(t_) > FRAME_TABLE_DIFF)
    return far >= FRAME_TABLE_SIDES and blue_in >= 3


DIST_TABLE_DIFF = 60.0               # (colour distance, R+G+B steps) the card's border must stand out from the table by to be measured
OUTSIDE_RATIO = 0.4                  # a side is on an INNER line when the band just outside it is this much like the card (not like the table) ...
OUTSIDE_MIN = 100.0                  # ... and at least this far from the table colour


DEEP_BANDS = tuple((a, a + 8) for a in range(16, 96, 8))   # thin bands further out, looked through for the place where a wide border ends
DEEP_CARD, DEEP_TABLE = 0.6, 0.25    # it ends SHARPLY: still this much of the just-outside distance from the table, and two bands on no more than this (lit floor fades slowly: owner photos)


def sides_inside_border(img, quad):
    """Which sides of the outline lie INSIDE the card's own border (a yellow, silver or white border still shows just outside the line). Per side: the
    colour just outside the outline against the table colour well outside. A real edge has table just outside (distance under 35 on the owner's photos);
    a side inside the border has card colour (170 and more). -> list of side numbers."""
    bad = []
    near = _frame_bands(img, quad, clip=True)
    mids = _frame_bands(img, quad, mid=True, clip=True)
    # The look further out is for CLOSE photos only (the usual far band does not fit on some side). With table all round the card the check stays as it
    # was: on a patterned playmat a patch of the mat can end as sharply as a border does.
    close = any(t_ is None for _, _, t_ in _frame_bands(img, quad))
    deep = [_frame_bands(img, quad, mid=b, clip=True) for b in DEEP_BANDS] if close else []
    for i, (i_, o_, t_) in enumerate(near):
        if i_ is None or o_ is None or t_ is None:
            continue
        out_d = float(np.abs(o_ - t_).sum())
        in_d = float(np.abs(i_ - t_).sum())
        if out_d < OUTSIDE_MIN or out_d < OUTSIDE_RATIO * max(in_d, 1.0):
            continue
        dist = [None if d_[i][0] is None else float(np.abs(d_[i][0] - t_).sum()) for d_ in deep]
        # (a border ENDS: 24 to 40 px further out the photo is table again. Lit floor or a shadow fades slowly and is as bright there as just outside.)
        ends = (0.0 if mids[i][0] is None else float(np.abs(mids[i][0] - t_).sum())) <= 0.5 * out_d
        # (a side put DEEP inside the card: the card goes on past 40, then stops sharply where the table starts)
        ends = ends or close and any(a is not None and b is not None and a >= DEEP_CARD * out_d and b <= DEEP_TABLE * out_d for a, b in zip(dist, dist[2:]))
        if ends:
            bad.append(i)
    return bad


def _step_out_to_edge(img, quad, metric="blue"):
    """The outline is on a back's inner border edge. On every side, measure how blue the photo is moving outward (the blue border, then the table)
    and put the side where the blue falls to halfway to the table's level; two places per side (each half) so a slightly skewed outline is put
    straight. Looks out to 12 % of the card. -> a new quad that passes the same back check, or None."""
    arr = getattr(img, "_arr", None)
    if arr is None:
        arr = np.asarray(img.convert("RGB"), dtype=np.float32)
        try:
            img._arr = arr
        except AttributeError:
            pass
    h, w = arr.shape[:2]
    bl0 = arr[..., 2] - (arr[..., 0] + arr[..., 1]) / 2
    bl = bl0
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    wd = (_len(q[0], q[1]) + _len(q[3], q[2])) / 2
    ht = (_len(q[0], q[3]) + _len(q[1], q[2])) / 2
    lines = []
    need = FRAME_TABLE_DIFF if metric == "blue" else DIST_TABLE_DIFF
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        d = e - p
        n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
        if np.dot(n, (p + e) / 2 - c) < 0:
            n = -n
        across = ht if abs(n[0]) > abs(n[1]) else wd
        reach = int(0.12 * across)
        offs = np.arange(0, reach + 40)
        found = []
        if metric != "blue":                                          # distance of every pixel from this side's table colour (taken well outside the card)
            fb = [p + d * t + n * o for t in np.linspace(0.2, 0.8, 12) for o in (reach + 14, reach + 24, reach + 34)]
            fb = np.array(fb)
            fx, fy = fb[:, 0].astype(int), fb[:, 1].astype(int)
            okf = (fx >= 0) & (fx < w) & (fy >= 0) & (fy < h)
            if okf.sum() < 10:
                return None
            tcol = np.median(arr[fy[okf], fx[okf]], axis=0)
            bl = np.abs(arr - tcol[None, None, :]).sum(axis=2)
        for lo, hi in ((0.1, 0.3), (0.4, 0.6), (0.7, 0.9)):
            ts = np.linspace(lo, hi, 20)
            prof = []
            for o in offs:
                pts = p[None, :] + d[None, :] * ts[:, None] + n[None, :] * o
                xs, ys = pts[:, 0].astype(int), pts[:, 1].astype(int)
                ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
                prof.append(float(np.median(bl[ys[ok], xs[ok]])) if ok.sum() >= 10 else np.nan)
            prof = np.convolve(np.nan_to_num(np.array(prof), nan=0.0), np.ones(3) / 3, mode="same")
            border = float(np.percentile(prof[:reach + 8], 85)) if metric == "blue" else float(np.max(prof[:reach + 8]))             # the blue border's level (its inner part can be paler: the art edge); for the colour-distance metric the border's own brightest band
            table = float(np.median(prof[reach + 10:reach + 38]))
            if DEBUG_STEP: print('  side', i, 'part', lo, 'border', round(border), 'table', round(table), 'prof', [round(v) for v in prof[:reach+40:6]])
            if border - table < need:                                       # no blue border outside this part of the side: the outline is already on the table's edge here
                found.append(0.0)
                continue
            half = border * STEP_LEVEL + table * (1 - STEP_LEVEL)
            peak = int(np.argmax(prof[:reach + 8]))
            idx = next((int(o) for o in range(peak, reach + 14) if prof[o] < half and (prof[o:o + 6] < half).all()), None)
            if idx is None:
                if DEBUG_STEP: print('step: no end found side', i, 'part', lo, 'border', round(border), 'table', round(table), 'half', round(half))
                return None
            found.append(float(idx))
        if DEBUG_STEP: print('step side', i, found, 'across', round(across))
        if max(found) - min(found) > 0.04 * across:                      # the three places disagree a lot: this is not one straight edge
            return None
        tc = np.array([0.2, 0.5, 0.8])
        slope, base = np.polyfit(tc, np.array(found), 1)
        if float(np.max(np.abs(np.array(found) - (base + slope * tc)))) > 3.0:     # not straight enough to trust a slope: keep the side parallel to the old one
            slope, base = 0.0, float(np.median(found))
        lines.append((p + n * base, e + n * (base + slope)))
    cand = card_lines.corners_from_lines(lines, None)
    if cand is None or not _shape_ok(cand) or back_frame_wrong(img, cand):
        return None
    snapped = _snap_small(img, cand)
    return snapped if snapped is not None and _shape_ok(snapped) and not back_frame_wrong(img, snapped) else cand


SNAP_REACH = 7                       # px a measured side may still slide onto a real straight edge
SNAP_SHARE = 0.7


def _snap_small(img, quad):
    """Each side of a measured outline slides at most SNAP_REACH px onto the straight edge most of its points agree on (a faint one counts), so the
    corners are not carried off by a small error in the two measurements per side. A side with no such edge stays where it is."""
    a = card_lines.blurred(img)
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    lines = []
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        share, base, slope, n = card_lines.side_line(a, p, e, c, SNAP_REACH, step=GROW_STEP)
        lines.append((p + n * (base - slope * 0.5), e + n * (base + slope * 0.5)) if share >= SNAP_SHARE else (p, e))
    return card_lines.corners_from_lines(lines, None)


FRAME_OUTSIDE = 12.0                 # blue-ness (b minus the mean of r and g) just outside the outline must not exceed the far table by this much


def blue_frame_outside(big):
    """For a BACK: is the card's blue border still visible just OUTSIDE the found outline? Then the outline sits on the inner edge of the
    border (a back's outer edge is a dark blue on a dark table and easy to miss). `big` = the straightened card with MARGIN px of
    surroundings. True when at least two sides show more blue 4 to 16 px outside the outline than 28 to 38 px outside it."""
    a = np.asarray(big.convert("RGB"), dtype=np.float32)
    blue = a[..., 2] - (a[..., 0] + a[..., 1]) / 2
    m = MARGIN
    x0, x1, y0, y1 = m, m + W, m, m + H
    rows, cols = slice(y0 + int(H * 0.25), y0 + int(H * 0.75)), slice(x0 + int(W * 0.25), x0 + int(W * 0.75))
    near_far = []
    for name in ("left", "right", "top", "bottom"):
        if name == "left":
            near, far = blue[rows, x0 - 16:x0 - 4], blue[rows, x0 - 38:x0 - 28]
        elif name == "right":
            near, far = blue[rows, x1 + 4:x1 + 16], blue[rows, x1 + 28:x1 + 38]
        elif name == "top":
            near, far = blue[y0 - 16:y0 - 4, cols], blue[y0 - 38:y0 - 28, cols]
        else:
            near, far = blue[y1 + 4:y1 + 16, cols], blue[y1 + 28:y1 + 38, cols]
        if near.size and far.size:
            near_far.append(float(np.median(near) - np.median(far)))
    return sum(1 for d in near_far if d > FRAME_OUTSIDE) >= 2


SQUARE_CORNER_WEDGE = 0.12           # median table-coloured share of the four corner windows below this = square outer corners = a sleeve


def corner_wedge(big):
    """Share of a 30x30 window at each outer corner of the outline that is the colour of the table just outside (a bare card has rounded
    corners, so some table shows there: 0.2 to 0.45 on the owner's bare cards; a card in a sleeve has the sleeve's square corner and
    shows 0.0 to 0.1). `big` = straightened card with MARGIN px around it. -> list of 4 shares."""
    a = np.asarray(big.convert("RGB"), dtype=np.float32)
    m = MARGIN
    out = []
    for cx, cy, sx, sy in ((m, m, 1, 1), (m + W, m, -1, 1), (m + W, m + H, -1, -1), (m, m + H, 1, -1)):
        win = a[min(cy, cy + sy * 30):max(cy, cy + sy * 30), min(cx, cx + sx * 30):max(cx, cx + sx * 30)]
        ref1 = a[min(cy - sy * 10, cy - sy * 2):max(cy - sy * 10, cy - sy * 2), min(cx + sx * 40, cx + sx * 80):max(cx + sx * 40, cx + sx * 80)].reshape(-1, 3)
        ref2 = a[min(cy + sy * 40, cy + sy * 80):max(cy + sy * 40, cy + sy * 80), min(cx - sx * 10, cx - sx * 2):max(cx - sx * 10, cx - sx * 2)].reshape(-1, 3)
        ref = np.median(np.vstack([ref1, ref2]), axis=0)
        out.append(float((np.abs(win - ref).sum(axis=2) < 45).mean()))
    return out


SLEEVE_TEXT = ("This card looks like it is in a sleeve or top-loader (its outer corners are square, and the plastic's rim is not the card's edge). "
               "Take it out and photograph it bare, so we measure the card and not the plastic.")


def _problem(code, text):
    return {"code": code, "text": text}


SOFT_CODES = ("too_small", "blurry", "glare")     # a photo with ONLY these can still be measured when the person chooses to carry on (lenient)
CORNER_NAMES = ("top left", "top right", "bottom right", "bottom left")


def analyze(photo, expect=None, level=False, hint=None, lenient=False):
    """photo: PIL image; expect: 'front' | 'back' | None; level: tilted photos are flattened (limits LEVEL_*) instead of refused;
    hint: the camera's card outline as 4 (x, y) fractions of the photo (see find_card).
    lenient: the person chose to carry on with a photo that is blurry, small or partly under glare, as long as the whole card is in view (no cut corners,
    not tilted, edges clear): it is then measured and the problems come back as "soft" (grade_combine widens the range and says so). Returns {"ok": bool, "problems": [...], ...measurements...}."""
    photo = ImageOps.exif_transpose(photo).convert("RGB")
    photo.thumbnail((1600, 1600))
    w0, h0 = photo.size
    found = find_card(photo, level, hint)
    if not found or not edges_trusted(photo, found[0]):
        # The shape we got is not on a real outline: do not guess "tilted" or "too small" and show nothing stretched.
        if _too_dark_photo(photo):                                     # a dim photo says so, instead of "edges not found"
            return {"ok": False, "problems": [_problem("too_dark", TOO_DARK_TEXT)]}
        text = NO_EDGES_TEXT
        if _is_dark(photo):
            text = NO_EDGES_DARK_TEXT
        elif np.mean(np.asarray(photo.resize((120, 120)).convert("L")) >= 245) > 0.04:        # lots of blown-out white: say so
            text += " Bright reflections can hide the edges, so tilt the card or move the light as well."
        return {"ok": False, "problems": [_problem("no_card", text)]}
    quad, fill, touches = found
    problems = []
    top_len, side_len = (_len(quad[0], quad[1]) + _len(quad[3], quad[2])) / 2, (_len(quad[0], quad[3]) + _len(quad[1], quad[2])) / 2
    card_w = min(top_len, side_len)
    if fill < FILL_MIN or card_w < MIN_CARD_PX:
        problems.append(_problem("too_small", "Take a closer photo: the card should fill most of the picture."))
    margin = 0.012
    cut = touches or any(x < margin * w0 or x > (1 - margin) * w0 or y < margin * h0 or y > (1 - margin) * h0 for x, y in quad)
    unseen = []
    if cut:
        unseen = [CORNER_NAMES[i] for i, (x, y) in enumerate(quad) if x < margin * w0 or x > (1 - margin) * w0 or y < margin * h0 or y > (1 - margin) * h0]
        where = ", ".join(unseen) if unseen else "an edge"
        problems.append(_problem("corners_cut", f"The card is cut off by the edge of the picture (at the {where}). Move back a little so the whole card, with some table around it, is in the picture."))
    tl, tr, br, bl = quad
    top, bot, lef, rig = _len(tl, tr), _len(bl, br), _len(tl, bl), _len(tr, br)
    if (_len(tl, tr) + _len(bl, br)) > (_len(tl, bl) + _len(tr, br)):
        top, bot, lef, rig = lef, rig, top, bot
    skew = min(min(top, bot) / max(top, bot), min(lef, rig) / max(lef, rig))
    aspect = ((lef + rig) / 2) / max(1.0, (top + bot) / 2)
    skew_min, asp_tol = (LEVEL_SKEW_MAX, LEVEL_ASPECT_TOL) if level else (SKEW_MAX, ASPECT_TOL)
    asp_err = _aspect_error(top, bot, lef, rig) if level else aspect / ASPECT - 1
    if skew < skew_min or abs(asp_err) > asp_tol:
        problems.append(_problem("tilted", TILT_TEXT_LEVEL if level else "The card looks tilted. Hold the phone straight above the card, parallel to the table."))
    if min(edge_contrast(photo, quad)) < EDGE_CONTRAST_MIN and not (_stepped_edge(photo, quad) or blue_edge_verified(photo, quad)):     # (a back stepped out to its outer edge was measured against the table already)
        problems.append(_problem("edge_unclear", "I can't see the card's edges clearly on one side. Take the card out of any sleeve or top-loader, put it on a plain, even surface that differs in colour from the card's border (see the tips) and retake."))
    big = straighten(photo, quad, MARGIN)
    table = table_colour(big)
    card = refine(big)
    sure_back = False
    if side_of(card)[0] == "back" and side_of(card)[1] >= 0.6:           # a back: its blue edge is looked for too (the outline can sit outside it, on a dark table's shadow)
        card = refine(big, True)
        sure_back = True
    sharp = sharpness(card)
    if sharp < BLUR_MIN:
        problems.append(_problem("blurry", "This photo is blurry. Hold still, tap the card to focus and retake it."))
    card_sharp = card                                                    # (the picture as photographed, for the marked-up copy shown to the person)
    hf, smoothed = None, False
    side0, conf0 = side_of(card)
    if side0 == "back" and conf0 >= 0.6:                                  # an over-sharpened or grainy back: bright halos and grain look like whitening, glare and scratches. Measure a softened copy.
        hf = high_freq(card)
        smoothed = hf is not None and hf > HF_SMOOTH
        if smoothed:
            card = card.filter(ImageFilter.GaussianBlur(SMOOTH_SIGMA))
    hidden = glare_mask(card)
    glare = glare_cells(card)
    hid_share = float(hidden.mean())
    parts = _hidden_parts(hidden)
    # Flash is fine. A bright spot is only a reason to retake when so much is under it that too little is left to measure.
    if hid_share > GLARE_REFUSE_SHARE or len(parts["corners"]) >= GLARE_REFUSE_CORNERS or len(parts["edges"]) >= GLARE_REFUSE_EDGES:
        where = glare[0] if glare else (parts["corners"] or parts["edges"] or ["middle"])[0]
        problems.append(_problem("glare", f"A bright spot hides too much of the card (around the {where}). Flash is fine, but a bright spot hides what is under it: "
                                          "tilt the card a little, or move the light to the side, then retake."))
    side, side_conf = side_of(card)
    if not any(p_["code"] in ("tilted", "corners_cut") for p_ in problems) and float(np.median(corner_wedge(big))) < SQUARE_CORNER_WEDGE:   # (a tilted shot has stretched corners)
        return {"ok": False, "problems": [_problem("sleeve", SLEEVE_TEXT)]}
    if side == "back" and side_conf >= 0.6 and (blue_frame_outside(big) or back_frame_wrong(photo, quad)):
        # the outline is on the inner edge of the back's blue border: not the card's edge
        return {"ok": False, "problems": [_problem("no_card", NO_EDGES_DARK_TEXT if _is_dark(photo) else NO_EDGES_TEXT)]}
    if expect and side != expect and side_conf >= 0.6:
        problems.append(_problem("wrong_side", f"That looks like the {side}, please flip the card and take the {expect}.")
                        if not _too_dark_photo(photo) else _problem("too_dark", TOO_DARK_TEXT))        # (in a dim photo the front and back cannot be told apart: say the light is the problem)
    tilt = round(max(0.0, TILT_DEG_PER_SKEW * (1 - skew)), 1)
    out = {"ok": not problems, "problems": problems, "side": side, "side_conf": side_conf,
           "fill": round(fill, 2), "sharpness": round(sharp, 1), "skew": round(skew, 2), "glare": glare, "tilt": tilt}
    if problems and lenient and all(p["code"] in SOFT_CODES for p in problems):
        out["soft"] = problems                           # carried on by choice: measured below, and the combined grade says so
        out["problems"], out["ok"] = [], True
        problems = []
    if problems and any(p["code"] in ("corners_cut", "too_small", "tilted", "blurry", "glare", "wrong_side", "edge_unclear") for p in problems):
        out["outline"] = [[round(x / w0, 4), round(y / h0, 4)] for x, y in quad]   # the found card on the owner's own photo, 0..1 of its width/height
        if unseen:
            out["unseen"] = unseen                       # which corners the picture cut off: the page marks them on the person's photo
        return out
    out.update(measure(card, side, table, hidden))
    out["smoothed"] = round(hf, 2) if smoothed else None               # set = measured on a softened copy because the photo is over-sharpened or grainy (the combined grade says so)
    out["hidden"] = {"share": round(hid_share, 3), "corners": parts["corners"], "edges": parts["edges"]}
    out["far_blur"] = far_side_blur(big, quad)                          # None = could not be measured
    out["annotated"], out["marks"] = _annotated(card_sharp, out, hidden)          # marks = how many circles and boxes were drawn
    out["editor"] = editor_payload(big, out.get("centering"), sure_back)
    out["quad"] = [[round(float(x) / w0, 4), round(float(y) / h0, 4)] for x, y in quad]            # the corners that were used, 0..1 of the photo (the page lets the person move them)
    if level and skew < LEVEL_FLAT_SKEW:                              # the photo was tilted and has been flattened: show the person what we measured
        out["leveled"] = True
        out["flat"] = _jpeg_url(card, 360)
    return out


HF_SMOOTH = 2.2                      # a back whose plain blue field has more fine-grain contrast than this (grey levels, mean |pixel - 1 px blur|) is over-sharpened or noisy (measured: as-sent owner backs 0.6 to 1.9, phone-sharpened copies of the same backs 1.4 to 4.0)
SMOOTH_SIGMA = 1.2                   # px: the card is softened this much before wear is measured, so a sharpening halo or grain is not read as whitening or scratches


def high_freq(card):
    """Fine-grain contrast of a back's plain blue field (None when too little of it is plain to say)."""
    plain = _plain_back_area(card)
    if int(plain.sum()) < 6000:
        return None
    a = np.asarray(ImageOps.grayscale(card), dtype=np.float32)
    b = np.asarray(ImageOps.grayscale(card).filter(ImageFilter.GaussianBlur(1.0)), dtype=np.float32)
    return float(np.abs(a - b)[plain].mean())


def _hidden_parts(hidden):
    """Which corner tips and edge strips of the flat card are mostly under glare (names as in the measurements)."""
    corners = []
    for name, (x0, y0) in {"top left": (0, 0), "top right": (W - 22, 0), "bottom left": (0, H - 22), "bottom right": (W - 22, H - 22)}.items():
        if hidden[y0:y0 + 22, x0:x0 + 22].mean() > HIDE_PART:
            corners.append(name)
    edges = [n for n, hm in (("top", hidden[:EDGE, SKIP:-SKIP]), ("bottom", hidden[-EDGE:, SKIP:-SKIP]),
                             ("left", hidden[SKIP:-SKIP, :EDGE]), ("right", hidden[SKIP:-SKIP, -EDGE:])) if hm.mean() > HIDE_PART]
    return {"corners": corners, "edges": edges}


RIM_TABLE_DARK = 120.0               # the table right outside a corner must be this dark (mean of R, G, B) for the rim to be judged: paper is about 200+
RIM_ARC_STEPS = 60
RIM_WHITE_RED, RIM_WHITE_GREEN, RIM_BLUE_SLACK = 45.0, 40.0, 10.0
RIM_CORNER_SHARE = 0.40              # a corner counts when this share of its curve has a paper-white pixel
RIM_MIN_CORNERS = 3                  # ... and only when this many corners of the back do (one alone is table light or glitter: Yveltal AR 0.82, red Scrafty 0.43)


def corner_rim(card, table):
    """Whitening right on the rounded curve of a BACK's corners (the owner's measure): walk along each corner's curve and count the share of the curve
    where a pixel is paper-white (red and green well above that corner's own blue, blue not below it). Only where the table just outside the corner is
    clearly darker than paper: on a light table the table itself is white, so then None (not judged). -> {corner: share or None}"""
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    r = STANDARD_RADIUS
    out = {}
    for name, (cx, cy, t0) in {"top left": (r, r, 180), "top right": (W - r, r, 270), "bottom right": (W - r, H - r, 0), "bottom left": (r, H - r, 90)}.items():
        tc = table.get(name) if isinstance(table, dict) else table
        if tc is None or float(np.mean(tc)) > RIM_TABLE_DARK:
            out[name] = None
            continue
        blue = np.median(a[int(cy) - 4:int(cy) + 4, int(cx) - 4:int(cx) + 4].reshape(-1, 3), axis=0)
        hit = n = 0
        for t in np.linspace(t0 + 5, t0 + 85, RIM_ARC_STEPS):
            dx, dy = np.cos(np.radians(t)), np.sin(np.radians(t))
            v = []
            for rr in np.arange(r - 11, r + 6):
                x, y = int(cx + dx * rr), int(cy + dy * rr)
                if 0 <= x < W and 0 <= y < H:
                    v.append(a[y, x])
            if not v:
                continue
            v = np.array(v)
            n += 1
            hit += bool(((v[:, 0] - blue[0] > RIM_WHITE_RED) & (v[:, 1] - blue[1] > RIM_WHITE_GREEN) & (v[:, 2] >= blue[2] - RIM_BLUE_SLACK)).any())
        out[name] = round(hit / n, 2) if n else None
    return out


def measure(card, side, table=None, hidden=None):
    cen = centering(card, hidden)
    sure = side == "back"
    corners = corner_wear(card, cen["widths"], hidden, table, sure)
    for name, r in corner_rounding(card, table, cen["widths"], hidden).items():
        corners[name].update(r)
    if sure and table is not None:
        for name, v in corner_rim(card, table).items():
            corners[name]["rim"] = v
    return {"centering": cen, "edges": edge_wear(card, cen["widths"], hidden, table, sure), "corners": corners, "surface": surface(card, side, hidden)}


def _jpeg_url(img, width):
    im = img.copy()
    im.thumbnail((width, int(width * ASPECT)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=78)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _annotated(card, m, hidden=None):
    """The straightened card with the problem spots circled (red = clear problem, amber = small one). Areas hidden by glare are greyed out."""
    im = card.copy()
    if hidden is not None and hidden.any():
        grey = Image.new("RGB", im.size, (110, 110, 120))
        im = Image.composite(Image.blend(im, grey, 0.55), im, Image.fromarray((hidden * 255).astype(np.uint8)))
    d = ImageDraw.Draw(im)
    marks = 0
    for name, (x0, y0) in {"top left": (0, 0), "top right": (W, 0), "bottom left": (0, H), "bottom right": (W, H)}.items():
        rim = m["corners"][name].get("rim")
        rim_corners = [c for c, v in m["corners"].items() if (v.get("rim") or 0) >= RIM_CORNER_SHARE]
        if (m["corners"][name]["share"] or 0) > 0.08 or (rim is not None and rim >= RIM_CORNER_SHARE and len(rim_corners) >= RIM_MIN_CORNERS):                 # (the first score step: every point taken off a corner has a circle)
            d.ellipse((x0 - 60 if x0 else 0, y0 - 60 if y0 else 0, x0 if x0 else 60, y0 if y0 else 60), outline=(255, 60, 50), width=6)
            marks += 1
    for name, e in m["edges"].items():
        for p in e["spots"]:
            x, y = {"top": (p, 6), "bottom": (p, H - 6), "left": (6, p), "right": (W - 6, p)}[name]
            d.ellipse((x - 22, y - 22, x + 22, y + 22), outline=(255, 170, 40), width=5)
            marks += 1
    for x, y in m["surface"]["spots"]:
        d.rectangle((x - 30, y - 30, x + 30, y + 30), outline=(255, 170, 40), width=4)
        marks += 1
    return _jpeg_url(im, 360), marks
