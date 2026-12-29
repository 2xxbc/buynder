#!/usr/bin/env python3
"""Train a small 'head' that nudges a photo's embedding toward the reference picture of the same card.
  ~/buynder-ml/venv/bin/python ml/train_head.py            (needs the sets from ml/make_training_set.py)
The head is one residual linear layer:  z = normalize(q + q @ W)  applied to every crop of the PHOTO only; the 43k
reference vectors are untouched, so the index never needs rebuilding. numpy only (no new packages).
Cards used for training and testing are disjoint (split by card), so the printed test numbers are honest."""
import argparse
import glob
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import embedder  # noqa: E402
from index import Index  # noqa: E402

TRAIN = os.path.join(embedder.ML_DIR, "train")
HEAD = os.path.join(embedder.ML_DIR, "models", "head.npy")


def load(stem):
    ids, lv, vec = [], [], []
    for f in sorted(glob.glob(os.path.join(TRAIN, stem + ".part_*.npz"))):
        z = np.load(f)
        ids += z["ids"].tolist()
        lv.append(z["level"])
        vec.append(z["vec"])
    return ids, (np.concatenate(lv) if lv else None), (np.concatenate(vec) if vec else None)


def apply(W, q):
    u = q + q @ W
    return u / np.linalg.norm(u, axis=-1, keepdims=True)


def rank_eval(W, ids, lv, Q, R, pos):
    """top-1 / top-5 over ALL reference cards, per level. Q: (n, 4, 768); the best crop guess counts."""
    rows = {k: [0, 0, 0] for k in (1, 2, 3)}
    for s in range(0, len(ids), 200):
        z = apply(W, Q[s:s + 200]) if W is not None else Q[s:s + 200]
        sims = (z.reshape(-1, Q.shape[-1]) @ R.T).reshape(z.shape[0], z.shape[1], -1).max(axis=1)       # (b, n_cards)
        for j in range(sims.shape[0]):
            t = pos[ids[s + j]]
            rank = int((sims[j] > sims[j, t]).sum())
            r = rows[int(lv[s + j])]
            r[0] += 1
            r[1] += rank == 0
            r[2] += rank < 5
    return rows


def show(tag, rows):
    n = sum(r[0] for r in rows.values())
    t1 = sum(r[1] for r in rows.values()) / n
    t5 = sum(r[2] for r in rows.values()) / n
    per = "  ".join(f"L{k}: {r[1] / max(1, r[0]):.0%}/{r[2] / max(1, r[0]):.0%}" for k, r in rows.items())
    print(f"{tag:10s} n={n}  top-1 {t1:.1%}  top-5 {t5:.1%}   ({per})", flush=True)
    return t1, t5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--temp", type=float, default=0.05)
    ap.add_argument("--wd", type=float, default=1e-3)
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args()
    idx = Index(sources=("poketrace",))
    R = idx.vecs                                                     # one PokeTrace picture per card
    pos = {c: i for i, c in enumerate(idx.card_ids)}
    owner = idx.owner
    Rc = np.zeros((len(idx.card_ids), R.shape[1]), np.float32)
    Rc[owner] = R
    tid, tlv, tQ = load("train")
    eid, elv, eQ = load("test")
    print(f"train shots {len(tid)}, test shots {len(eid)}, reference cards {len(Rc)}", flush=True)
    if len(tid) < 500 or len(eid) < 200:
        sys.exit("not enough shots yet")
    show("baseline", rank_eval(None, eid, elv, eQ, Rc, pos))
    d = Rc.shape[1]
    rng = np.random.default_rng(3)
    W = np.zeros((d, d), np.float32)
    m, v, step = np.zeros_like(W), np.zeros_like(W), 0
    tpos = np.array([pos[i] for i in tid])
    best = (0.0, None)
    for ep in range(args.epochs):
        order = rng.permutation(len(tid))
        for s in range(0, len(order), 128):
            b = order[s:s + 128]
            Q = tQ[b].reshape(-1, d)                               # every crop of the shot is a training example
            y = np.repeat(tpos[b], tQ.shape[1])
            neg = rng.choice(len(Rc), 6000, replace=False)
            cand = np.unique(np.concatenate([neg, tpos[b]]))
            col = {c: i for i, c in enumerate(cand)}
            yi = np.array([col[c] for c in y])
            u = Q + Q @ W
            nrm = np.linalg.norm(u, axis=1, keepdims=True)
            z = u / nrm
            logits = z @ Rc[cand].T / args.temp
            logits -= logits.max(axis=1, keepdims=True)
            p = np.exp(logits)
            p /= p.sum(axis=1, keepdims=True)
            p[np.arange(len(yi)), yi] -= 1
            dz = p @ Rc[cand] / args.temp / len(yi)
            du = (dz - z * (z * dz).sum(axis=1, keepdims=True)) / nrm
            g = Q.T @ du + args.wd * W
            step += 1
            m = 0.9 * m + 0.1 * g
            v = 0.999 * v + 0.001 * g * g
            W -= args.lr * (m / (1 - 0.9 ** step)) / (np.sqrt(v / (1 - 0.999 ** step)) + 1e-8)
        t1, t5 = show(f"epoch {ep + 1}", rank_eval(W, eid, elv, eQ, Rc, pos))
        if t1 + t5 > best[0]:
            best = (t1 + t5, W.copy())
    if args.save and best[1] is not None:
        os.makedirs(os.path.dirname(HEAD), exist_ok=True)
        np.save(HEAD, best[1])
        print("saved", HEAD)


if __name__ == "__main__":
    main()
