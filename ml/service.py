#!/usr/bin/env python3
"""A tiny local service (127.0.0.1 only) that app.py calls to identify a card photo. ML venv.
  POST /identify   body = image bytes (JPEG/PNG/WebP, up to 16 MB), optional ?slab=1  ->  JSON
  POST /grade-photo body = image bytes, ?side=front|back  ->  JSON (grade check: photo gate + measurements, see grading.py)
  GET  /health     -> {"ok": true, "cards": N}
If this is down, app.py just uses the text-based scanner. Install as a service with deploy/buynder-ml.service."""
import io
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image  # noqa: E402

from identify import Identifier  # noqa: E402

HOST, PORT = "127.0.0.1", int(os.environ.get("BUYNDER_ML_PORT", "5055"))
MAX_BODY = 16 * 1024 * 1024
ID = None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path == "/health":
            return self._send(200, {"ok": True, "cards": len(ID.index.card_ids), "sealed": len(ID.sealed.keys) if ID.sealed else 0})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        url = urlparse(self.path)
        if url.path not in ("/identify", "/grade-photo"):
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._send(413, {"error": "bad size"})
        try:
            # only the formats we accept are ever parsed (Pillow's other readers are where its published holes were); size is checked before decoding
            img = Image.open(io.BytesIO(self.rfile.read(n)), formats=["JPEG", "PNG", "WEBP"])
            if img.width * img.height > 50_000_000:
                return self._send(413, {"error": "too large"})
            img.load()
        except Exception:
            return self._send(400, {"error": "not an image"})
        q = parse_qs(url.query)
        if url.path == "/grade-photo":
            import grading
            side = q.get("side", [""])[0]
            hint = None
            if q.get("hint"):
                try:
                    hint = json.loads(q["hint"][0])
                except ValueError:
                    hint = None
            try:
                return self._send(200, grading.analyze(img, side if side in ("front", "back") else None, level=q.get("level", ["0"])[0] == "1", hint=hint, lenient=q.get("lenient", ["0"])[0] == "1"))
            except Exception:                                  # a photo the measuring cannot handle is a retake, not a crash
                return self._send(200, {"ok": False, "problems": [{"code": "unreadable", "text": "I couldn't read that photo. Retake it on a plain surface, in good light."}]})
        slab = q.get("slab", ["0"])[0] == "1"
        try:
            top = max(1, min(100, int(q.get("top", ["12"])[0])))
        except ValueError:
            top = 12
        self._send(200, ID.identify(img, top=top, slab=slab))

    def log_message(self, *a):          # quiet: no photo data or addresses in logs
        pass


def main():
    global ID
    ID = Identifier()
    print(f"index: {len(ID.index.card_ids)} cards, {len(ID.index.keys)} pictures; listening on {HOST}:{PORT}", flush=True)
    try:                                   # the first real photo after a restart took 6+ s (model and index waking up) and timed out
        for _ in range(2):                 # into the slow text-only scan: wake everything up with sharp noise before listening
            ID.identify(Image.effect_noise((600, 840), 64).convert("RGB"), top=5)
        print("warm-up done", flush=True)
    except Exception as exc:               # never stop the service over a warm-up
        print(f"warm-up skipped: {exc}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    os.umask(0o077)    # files this job writes are readable by their owner only
    main()
