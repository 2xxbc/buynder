"""Find a card (or its sleeve) from long straight edges (numpy + Pillow only).

The colour-blob finder in grading.find_card works on a plain table. On a hand, a desk or a patterned playmat the biggest
blob is not the card. Here we look for straight lines instead:
  1. edge strength and direction on a small copy of the photo;
  2. every edge pixel votes for the lines that pass through it and run along its edge (an oriented Hough vote);
  3. the strongest near-horizontal and near-vertical lines are paired into rectangles that are card-shaped
     (63:88 within a margin, corners near 90 degrees, as perspective allows);
  4. each rectangle is scored by how much of its outline lies on real edges, and the best one is taken;
  5. its four sides are refined on the full-size photo and the corners re-made from the refined sides.
The caller still decides whether to trust the result (grading.card_edges_found) and the photo gate is unchanged."""
import weakref

import numpy as np
from PIL import Image, ImageFilter

ASPECT = 88 / 63
SIDE_SMALL = 360                     # the line search runs on a copy with this long side
PEAKS = 9                            # strongest lines kept per direction group
STEP = 45.0                          # colour step (R+G+B) that counts as an edge in the full-size refinement
REACH_FRAC = 0.045                   # refine: how far a side may slide (share of the photo long side), enough to reach the outer edge from the printed border


def _small(img):
    w0, h0 = img.size
    s = SIDE_SMALL / max(w0, h0)
    sm = img.resize((max(16, int(w0 * s)), max(16, int(h0 * s))), Image.BILINEAR).filter(ImageFilter.GaussianBlur(1.0))
    return np.asarray(sm, dtype=np.float32), s


def _gradients(a):
    """Colour gradient magnitude and angle (of the gradient, i.e. across the edge) from the three channels."""
    gx = np.zeros(a.shape[:2], np.float32)
    gy = np.zeros(a.shape[:2], np.float32)
    best = np.zeros(a.shape[:2], np.float32)
    for c in range(3):
        ch = a[..., c]
        x = np.zeros_like(ch)
        y = np.zeros_like(ch)
        x[:, 1:-1] = ch[:, 2:] - ch[:, :-2]
        y[1:-1, :] = ch[2:, :] - ch[:-2, :]
        m = np.hypot(x, y)
        take = m > best
        gx[take], gy[take], best[take] = x[take], y[take], m[take]
    return best, np.arctan2(gy, gx)


def _hough(mag, ang, thresh):
    """Oriented Hough: each edge pixel votes (weighted by strength) only for lines whose normal is its gradient direction +-6 degrees.
    -> accumulator [theta in 0..179 degrees, rho + offset], offset"""
    h, w = mag.shape
    diag = int(np.hypot(h, w)) + 2
    acc = np.zeros((180, 2 * diag + 1), np.float32)
    ys, xs = np.nonzero(mag > thresh)
    if ys.size > 9000:                                   # keep the strongest edge pixels
        order = np.argsort(-mag[ys, xs])[:9000]
        ys, xs = ys[order], xs[order]
    wts = mag[ys, xs]
    deg = (np.degrees(ang[ys, xs]) % 180).astype(np.float32)
    for dd in range(-6, 7):
        th = np.round(deg + dd).astype(int) % 180
        r = np.radians(th)
        rho = np.round(xs * np.cos(r) + ys * np.sin(r)).astype(int) + diag
        np.add.at(acc, (th, rho), wts * (1.0 - abs(dd) / 8.0))
    return acc, diag


def _peaks(acc, diag, lo, hi, n):
    """Strongest local maxima with theta (degrees, mod 180) in [lo, hi] (the range may wrap round 180)."""
    thetas = [t % 180 for t in range(lo, hi + 1)]
    sub = acc[thetas]
    padded = np.pad(sub, ((1, 1), (3, 3)), mode="constant")
    core = padded[1:-1, 3:-3]
    is_max = np.ones_like(core, bool)
    for dt in (-1, 0, 1):
        for dr in (-3, 0, 3):
            if dt or dr:
                is_max &= core >= padded[1 + dt:padded.shape[0] - 1 + dt, 3 + dr:padded.shape[1] - 3 + dr]
    idx = np.argwhere(is_max & (core > 0))
    vals = core[idx[:, 0], idx[:, 1]]
    out, taken = [], []
    for k in np.argsort(-vals):
        ti, ri = idx[k]
        th, rho = thetas[ti], ri - diag
        if any(abs(rho - r2) < 6 and min(abs(th - t2), 180 - abs(th - t2)) < 6 for t2, r2 in taken):
            continue
        taken.append((th, rho))
        out.append((th, rho, float(vals[k])))
        if len(out) == n:
            break
    return out


def _line_pts(theta_deg, rho):
    """Normal form x cos t + y sin t = rho -> (point on the line, unit direction)."""
    t = np.radians(theta_deg)
    n = np.array([np.cos(t), np.sin(t)])
    return n * rho, np.array([-n[1], n[0]])


def _intersect(l1, l2):
    p1, d1 = _line_pts(l1[0], l1[1])
    p2, d2 = _line_pts(l2[0], l2[1])
    det = d1[0] * (-d2[1]) - d1[1] * (-d2[0])
    if abs(det) < 1e-6:
        return None
    t = ((p2[0] - p1[0]) * (-d2[1]) - (p2[1] - p1[1]) * (-d2[0])) / det
    return p1 + d1 * t


def _coverage(mag, ang, p, q, thresh):
    """Share of points along p->q that sit on an edge (strong step, gradient across the side). Looks 2 px either way."""
    h, w = mag.shape
    d = q - p
    ln = np.hypot(*d)
    if ln < 8:
        return 0.0
    nrm = np.array([d[1], -d[0]]) / ln
    ts = np.linspace(0.04, 0.96, max(16, int(ln / 3)))
    offs = np.arange(-2, 3)
    xs = np.rint(p[0] + d[0] * ts[:, None] + nrm[0] * offs[None, :]).astype(int)
    ys = np.rint(p[1] + d[1] * ts[:, None] + nrm[1] * offs[None, :]).astype(int)
    inb = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    xs, ys = np.clip(xs, 0, w - 1), np.clip(ys, 0, h - 1)
    good = inb & (mag[ys, xs] > thresh) & (np.abs(np.cos(ang[ys, xs]) * nrm[0] + np.sin(ang[ys, xs]) * nrm[1]) > 0.8)
    return float(good.any(axis=1).mean())


def _quads(h_lines, v_lines, shape):
    """Card-shaped rectangles from pairs of lines. Yields (corners TL,TR,BR,BL as float arrays, the 4 lines)."""
    H, W = shape
    for i, a in enumerate(h_lines):
        for b in h_lines[i + 1:]:
            if min(abs(a[0] - b[0]), 180 - abs(a[0] - b[0])) > 18:
                continue
            for j, c in enumerate(v_lines):
                for d in v_lines[j + 1:]:
                    if min(abs(c[0] - d[0]), 180 - abs(c[0] - d[0])) > 18:
                        continue
                    top, bot = (a, b) if a[1] * np.sin(np.radians(a[0])) < b[1] * np.sin(np.radians(b[0])) else (b, a)
                    lef, rig = (c, d) if c[1] * np.cos(np.radians(c[0])) < d[1] * np.cos(np.radians(d[0])) else (d, c)
                    pts = [_intersect(top, lef), _intersect(top, rig), _intersect(bot, rig), _intersect(bot, lef)]
                    if any(p is None for p in pts):
                        continue
                    q = np.array(pts)
                    if (q < -0.05 * max(H, W)).any() or (q[:, 0] > 1.05 * W).any() or (q[:, 1] > 1.05 * H).any():
                        continue
                    tl, tr, br, bl = q
                    wd, ht = (np.hypot(*(tr - tl)) + np.hypot(*(br - bl))) / 2, (np.hypot(*(bl - tl)) + np.hypot(*(br - tr))) / 2
                    if wd < 0.16 * max(H, W) or ht < 0.16 * max(H, W):
                        continue
                    asp = max(wd, ht) / min(wd, ht)
                    if abs(asp / ASPECT - 1) > 0.20:
                        continue
                    yield q, (top, rig, bot, lef), asp


def _poly_area(q):
    return 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1)))


def candidates(img, keep=5):
    """-> list of (score, quad in photo px TL,TR,BR,BL) best first, from straight lines. Empty if no card-shaped rectangle."""
    a, s = _small(img)
    mag, ang = _gradients(a)
    thresh = max(30.0, float(np.percentile(mag, 88)))
    acc, diag = _hough(mag, ang, thresh)
    h_lines = _peaks(acc, diag, 90 - 40, 90 + 40, PEAKS)               # normals near vertical = lines running (roughly) left-right
    v_lines = _peaks(acc, diag, -40, 40, PEAKS)                        # normals near horizontal = lines running up-down
    scored = []
    area_img = mag.shape[0] * mag.shape[1]
    for q, lines, asp in _quads(h_lines, v_lines, mag.shape):
        covs = [_coverage(mag, ang, q[k], q[(k + 1) % 4], thresh * 0.7) for k in range(4)]
        sc = 0.55 * min(covs) + 0.45 * float(np.mean(covs)) + 0.45 * _poly_area(q) / area_img - 1.2 * abs(asp / ASPECT - 1)
        scored.append((sc, q))
    scored.sort(key=lambda t: -t[0])
    return [(sc, (q / s)) for sc, q in scored[:keep]]


def side_line(a, p, e, c, reach, ts=None, step=None, lo=None, nearest=False):
    """The straight line along side p->e (photo px) that the most sample points agree on. `a` = blurred photo array, c = card centre.
    Samples 28 points; at each, every colour step (R+G+B difference across +-4 px) up to `reach` px either side is a candidate; then the
    best (offset at the middle, slope) pair is voted for. `lo`: look only at offsets from `lo` outwards (the card's own side is not a candidate); `nearest`: among the almost-best lines take the one nearest `lo` (the first edge outwards), not the outermost.
    -> (share of points on the line, base, slope, outward normal)"""
    h, w = a.shape[:2]
    ts = np.linspace(0.1, 0.9, 28) if ts is None else ts
    d = e - p
    n = np.array([d[1], -d[0]]) / max(1e-6, np.hypot(*d))
    if np.dot(n, (p + e) / 2 - c) < 0:
        n = -n
    first = -reach if lo is None else lo
    offs = np.arange(first, reach + 1)
    pts = p[None, None, :] + d[None, None, :] * ts[:, None, None] + n[None, None, :] * offs[None, :, None]        # (T, O, 2)
    ins, out = pts - 4 * n, pts + 4 * n
    ok = ((ins[..., 0] >= 0) & (ins[..., 0] < w) & (ins[..., 1] >= 0) & (ins[..., 1] < h)
          & (out[..., 0] >= 0) & (out[..., 0] < w) & (out[..., 1] >= 0) & (out[..., 1] < h))
    ix, iy = np.clip(ins[..., 0].astype(int), 0, w - 1), np.clip(ins[..., 1].astype(int), 0, h - 1)
    ox, oy = np.clip(out[..., 0].astype(int), 0, w - 1), np.clip(out[..., 1].astype(int), 0, h - 1)
    v = np.abs(a[iy, ix] - a[oy, ox]).sum(axis=2) * ok                                                          # (T, O)
    peak = np.zeros_like(v, dtype=bool)
    peak[:, 1:-1] = (v[:, 1:-1] >= (STEP if step is None else step)) & (v[:, 1:-1] >= v[:, :-2]) & (v[:, 1:-1] >= v[:, 2:])
    occ = peak.copy()                                                                                           # a step within 2 px of the line agrees with it
    for sh in (1, 2):
        occ[:, sh:] |= peak[:, :-sh]
        occ[:, :-sh] |= peak[:, sh:]
    bases = offs.copy()
    slopes = np.arange(-reach, reach + 1, 2.0)
    pos = np.rint(bases[None, :, None] + slopes[:, None, None] * (ts[None, None, :] - 0.5)).astype(int) - first   # (S, B, T)
    inside = (pos >= 0) & (pos < len(offs))
    hit = (occ[np.arange(len(ts))[None, None, :], np.clip(pos, 0, len(offs) - 1)] & inside).sum(axis=2)         # (S, B)
    top = int(hit.max())
    near = np.argwhere(hit >= top - 1)                                   # almost as good as the best: prefer the OUTERMOST of them,
    sign = -1 if nearest else 1
    si, bi = max(near, key=lambda sb: (sign * bases[sb[1]], -abs(slopes[sb[0]])))   # so the card's edge wins over its printed border
    return float(hit[si, bi]) / len(ts), float(bases[bi]), float(slopes[si]), n


_blur_cache = [None, None]           # [weak reference to the photo, its blurred array]: one photo is blurred once, not 20 times


def blurred(img):
    if _blur_cache[0] is not None and _blur_cache[0]() is img:
        return _blur_cache[1]
    arr = np.asarray(img.filter(ImageFilter.GaussianBlur(1.5)), dtype=np.float32)
    _blur_cache[0], _blur_cache[1] = weakref.ref(img), arr
    return arr


def refine_quad(img, quad):
    """Slide each side of `quad` (photo px) to the straight line most of its points agree on, then re-make the corners from the
    four lines. Returns the input unchanged if a side has no clear line (fewer than a third of the points agree)."""
    a = blurred(img)
    h, w = a.shape[:2]
    reach = max(14, int(REACH_FRAC * max(w, h)))
    q = np.array(quad, dtype=np.float64)
    c = q.mean(axis=0)
    lines = []
    for i in range(4):
        p, e = q[i], q[(i + 1) % 4]
        share, base, slope, n = side_line(a, p, e, c, reach)
        if share < 0.35:
            return quad
        lines.append((p + n * (base - slope * 0.5), e + n * (base + slope * 0.5)))
    return corners_from_lines(lines, quad)


def corners_from_lines(lines, fallback):
    """4 side lines [(point, point)] in order -> the 4 corners (side k-1 meets side k); `fallback` when two sides are parallel."""
    out = []
    for k in range(4):                                     # corner k = side (k-1) meets side k
        (p1, e1), (p2, e2) = lines[(k - 1) % 4], lines[k]
        d1, d2 = e1 - p1, e2 - p2
        det = d1[0] * (-d2[1]) - d1[1] * (-d2[0])
        if abs(det) < 1e-6:
            return fallback
        t = ((p2[0] - p1[0]) * (-d2[1]) - (p2[1] - p1[1]) * (-d2[0])) / det
        out.append(tuple(p1 + d1 * t))
    return [(float(x), float(y)) for x, y in out]
