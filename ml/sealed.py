"""Sealed-product index, kept apart from the card index (ML venv). One picture per TCGplayer product id.

build():  every ~/buynder-ml/cache/sealed/<id>.img  ->  ~/buynder-ml/sealed_index.npz  (keys = product ids, vecs = 768 numbers)
          The picture is cut to the product first (TCGplayer pictures sit on a white page; a photo has no white frame).
SealedIndex.top(queries, k): queries = the photo's crop guesses (same as for cards) -> [(tcgplayer_id, similarity)]."""
import glob
import os
import sys
import time

import numpy as np
from PIL import Image

import embedder
import sealed_shots

FOLDER = os.path.join(embedder.ML_DIR, "cache", "sealed")
INDEX_FILE = os.path.join(embedder.ML_DIR, "sealed_index.npz")


class SealedIndex:
    def __init__(self, path=INDEX_FILE):
        z = np.load(path, allow_pickle=False)
        self.keys, self.vecs = z["keys"].tolist(), z["vecs"].astype(np.float32)

    def scores(self, queries):
        return (queries @ self.vecs.T).max(axis=0)          # best crop guess per product

    def top(self, queries, k=5):
        s = self.scores(queries)
        order = np.argsort(-s)[:k]
        return [(self.keys[i], float(s[i])) for i in order]


def load_picture(path):
    im = Image.open(path)
    im.load()
    return sealed_shots.autocrop(im)


def build(out=INDEX_FILE, folder=FOLDER, batch=32):
    files = sorted(glob.glob(os.path.join(folder, "*.img")))
    keys, vecs, t0 = [], [], time.time()
    for i in range(0, len(files), batch):
        ims, ks = [], []
        for f in files[i:i + batch]:
            try:
                ims.append(load_picture(f))
                ks.append(os.path.basename(f)[:-4])
            except Exception:
                pass
        vecs.append(embedder.embed(ims))
        keys += ks
        print(f"  {min(i + batch, len(files))}/{len(files)}  {time.time() - t0:.0f}s", flush=True)
    tmp = out + ".tmp.npz"
    np.savez(tmp, keys=np.array(keys), vecs=np.concatenate(vecs))
    os.replace(tmp, out)
    print("saved", len(keys), "products to", out)


if __name__ == "__main__":
    build(*sys.argv[1:2])
