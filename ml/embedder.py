"""Image embeddings for card matching (runs in the SEPARATE venv ~/buynder-ml/venv: numpy + onnxruntime + Pillow).

DINOv2-small (ONNX, CPU). A card is fed at 224x308 (16x22 patches, the card's own proportions, no centre crop that
would cut the art). The vector is [CLS token, mean of the patch tokens], each normalised, then joined and normalised
again: 768 numbers; two pictures of the same card point the same way (cosine similarity close to 1)."""
import os

import numpy as np
from PIL import Image

ML_DIR = os.environ.get("BUYNDER_ML_DIR") or os.path.expanduser("~/buynder-ml")
MODEL = os.path.join(ML_DIR, "models", "dinov2-small.onnx")
W, H = 224, 308
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)
_session = None


def session():
    global _session
    if _session is None:
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(os.environ.get("ML_THREADS", "3"))
        _session = ort.InferenceSession(MODEL, opts, providers=["CPUExecutionProvider"])
    return _session


def preprocess(img):
    img = img.convert("RGB").resize((W, H), Image.BICUBIC)
    a = np.asarray(img, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return (a - MEAN) / STD


def _unit(x):
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def embed(images, batch=16):
    """list of PIL images -> float32 array (n, 768), unit length."""
    out = []
    s = session()
    for i in range(0, len(images), batch):
        x = np.stack([preprocess(im) for im in images[i:i + batch]])
        hidden = s.run(None, {"pixel_values": x})[0]               # (b, 1 + 16*22, 384)
        cls, patches = hidden[:, 0], hidden[:, 1:].mean(axis=1)
        out.append(_unit(np.concatenate([_unit(cls), _unit(patches)], axis=1)))
    return np.concatenate(out).astype(np.float32) if out else np.zeros((0, 768), np.float32)
