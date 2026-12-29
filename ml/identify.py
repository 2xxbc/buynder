"""Photo in, closest cards out (ML venv). Blur check, several crop guesses, embedding, nearest neighbours."""
import numpy as np
from PIL import Image, ImageOps

import os

import embedder
from index import Index

SEALED_FILE = os.path.join(embedder.ML_DIR, "sealed_index.npz")      # built by ml/sealed.py (optional; boxes only)
USE_SEALED = os.environ.get("BUYNDER_ML_SEALED", "on") != "off"
SEALED_MARGIN = 0.035            # a box answer needs a better look-alike than any card by this much (all 27 real card photos stay cards at 0.035; 98% of fake box shots still go to boxes)

HEAD_FILE = os.path.join(embedder.ML_DIR, "models", "head.npy")      # trained by ml/train_head.py (optional)
USE_HEAD = os.environ.get("BUYNDER_ML_HEAD", "on") != "off"

# Where the card is, as fractions of the photo: the usual framing, a tighter one, nearly everything, the middle.
PRIOR = [(0.07, 0.09, 0.90, 0.88), (0.12, 0.12, 0.88, 0.86), (0.04, 0.05, 0.96, 0.96), (0.20, 0.20, 0.80, 0.80)]
BLUR_MIN = 25.0                  # variance of the Laplacian below this = too blurry (tuned on photos, see evaluate)
CLEAR_GAP = 0.04                 # best must beat the runner-up (a different card) by this cosine gap ...
HEAD_SCORE_TOP = 0.6                              # shown 'looks alike' score = similarity / this (the head's scores sit lower)
HEAD_CLEAR_GAP, HEAD_CLEAR_MIN = 0.05, 0.30      # the same two numbers when the trained head is used
CLEAR_MIN = 0.55                 # ... and be at least this similar


def sharpness(img):
    """Variance of the Laplacian on a 600px grey copy: high = sharp edges, low = blurry."""
    g = ImageOps.grayscale(img)
    g.thumbnail((600, 600))
    a = np.asarray(g, dtype=np.float32)
    lap = 4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
    return float(lap.var())

# Extra crop guesses used only to RANK box answers (a box fills the frame differently from a card: wider, shorter, off-centre).
BOX_EXTRA = [(0.0, 0.0, 1.0, 1.0), (0.10, 0.25, 0.90, 0.75), (0.15, 0.10, 0.85, 0.90), (0.05, 0.20, 0.95, 0.80), (0.0, 0.10, 1.0, 0.90), (0.12, 0.0, 0.88, 1.0)]


def box_crops_of(photo):
    w, h = photo.size
    return crops_of(photo) + [photo.crop((int(a * w), int(b * h), int(c * w), int(d * h))) for a, b, c, d in BOX_EXTRA]


def crops_of(photo):
    w, h = photo.size
    return [photo.crop((int(a * w), int(b * h), int(c * w), int(d * h))) for a, b, c, d in PRIOR]


class Identifier:
    def __init__(self):
        self.index = Index()
        self.sealed = None
        if USE_SEALED and os.path.exists(SEALED_FILE):
            from sealed import SealedIndex
            self.sealed = SealedIndex(SEALED_FILE)
        self.head = np.load(HEAD_FILE) if USE_HEAD and os.path.exists(HEAD_FILE) else None   # small learned correction of the photo's vectors

    def identify(self, photo, top=12, slab=False):
        photo = ImageOps.exif_transpose(photo).convert("RGB")
        photo.thumbnail((1400, 1400))
        sharp = sharpness(photo)
        if sharp < BLUR_MIN:
            return {"blurry": True, "sharpness": round(sharp, 1)}
        if slab:                                              # the card window inside a slab (label on top)
            w, h = photo.size
            photo = photo.crop((int(0.10 * w), int(0.25 * h), int(0.90 * w), int(0.95 * h)))
        q = embedder.embed(crops_of(photo))
        sealed = None if slab else self._sealed_answer(photo, q)
        if self.head is not None:
            q = q + q @ self.head
            q = q / np.linalg.norm(q, axis=1, keepdims=True)
        ranked = self.index.top(q, top)
        sims = [s for _, s in ranked]
        # With the head the scores sit on a lower scale but separate better (fake-shot test: gap >= 0.05 = right 99%+)
        min_sim, gap = (HEAD_CLEAR_MIN, HEAD_CLEAR_GAP) if self.head is not None else (CLEAR_MIN, CLEAR_GAP)
        best = bool(sims) and sims[0] >= min_sim and (len(sims) < 2 or sims[0] - sims[1] >= gap)
        out = {"blurry": False, "sharpness": round(sharp, 1),
                "cards": [{"poketrace_id": c, "similarity": round(s, 4), "score": round(min(1.0, s / HEAD_SCORE_TOP), 4) if self.head is not None else round(s, 4)}
                          for c, s in ranked],
                "best": ranked[0][0] if best else None}
        if sealed:
            out["sealed"] = sealed
        return out

    def _sealed_answer(self, photo, q):
        """The box look-alikes when the photo looks more like a sealed product than like any card (else None).
        Cards decide WHETHER it is a box (the usual crops); the extra box-shaped crops only improve the ORDER."""
        if self.sealed is None:
            return None
        cand = self.sealed.top(q, 10)
        if not cand or cand[0][1] <= float(self.index.scores(q).max()) + SEALED_MARGIN:
            return None
        cand = self.sealed.top(np.vstack([q, embedder.embed(box_crops_of(photo)[len(q):])]), 10)
        return [{"tcgplayer_id": k, "similarity": round(s, 4)} for k, s in cand]
