"""The reference index: every card's embedding(s) from the chunk files written by build_index.py."""
import glob
import os

import numpy as np

import embedder

INDEX = os.path.join(embedder.ML_DIR, "index")


class Index:
    def __init__(self, sources=("poketrace", "tcgplayer", "tcgdex")):
        keys, vecs = [], []
        for f in sorted(glob.glob(os.path.join(INDEX, "chunk_*.npz"))):
            z = np.load(f, allow_pickle=False)
            ks = z["keys"].tolist()
            keep = [i for i, k in enumerate(ks) if k.split("/")[0] in sources]
            keys += [ks[i] for i in keep]
            vecs.append(z["vecs"][keep])
        self.keys = keys
        self.vecs = np.concatenate(vecs) if vecs else np.zeros((0, 768), np.float32)
        self.card_ids = sorted({k.split("/", 1)[1] for k in keys})
        pos = {c: i for i, c in enumerate(self.card_ids)}
        self.owner = np.array([pos[k.split("/", 1)[1]] for k in keys], dtype=np.int64)
        self.source = np.array([k.split("/")[0] for k in keys])

    def scores(self, queries):
        """queries: (q, 768) unit vectors (several crop guesses of ONE photo) -> (n_cards,) best cosine per card."""
        sims = (queries @ self.vecs.T).max(axis=0)               # best crop guess per reference picture
        out = np.full(len(self.card_ids), -1.0, dtype=np.float32)
        np.maximum.at(out, self.owner, sims)                     # best reference picture per card
        return out

    def top(self, queries, k=5):
        s = self.scores(queries)
        order = np.argsort(-s)[:k]
        return [(self.card_ids[i], float(s[i])) for i in order]
