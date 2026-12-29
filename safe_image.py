"""Opening a photo a visitor sent, the careful way.

Every Image.open on something a visitor uploaded goes through open_photo():
  - Pillow is told which formats it may parse (formats=...). A file that is really another format (EPS, TIFF, GIF, BMP, ICO, PSD, PDF...)
    is never handed to that format's reader, because those readers are where Pillow's published holes have been. It is simply "not a photo".
  - The width x height is read from the header and checked BEFORE any pixels are decoded.
  - Pillow's own "decompression bomb" guard is set to the same limit.
iPhone photos work: a phone JPEG that carries extra pictures is read by the JPEG reader and called "MPO", which is on the list.
"""
import io

from PIL import Image

ACCEPTED = ("JPEG", "MPO", "PNG", "WEBP")      # format names a photo may report
READERS = ["JPEG", "PNG", "WEBP"]               # the only readers Pillow may use (the JPEG reader also gives iPhone "MPO" photos)
MAX_PIXELS = 50_000_000                       # about 50 megapixels; bigger is a decompression-bomb risk
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class BadPhoto(ValueError):
    """kind is "type" (not an accepted photo) or "size" (too many pixels)."""
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def open_photo(data, max_pixels=MAX_PIXELS):
    try:
        img = Image.open(io.BytesIO(data), formats=READERS)
    except Image.DecompressionBombError:
        raise BadPhoto("size")
    except Exception:
        raise BadPhoto("type")
    if img.format not in ACCEPTED:
        raise BadPhoto("type")
    if img.width * img.height > max_pixels:
        raise BadPhoto("size")
    return img


def photo_format(data):
    """"JPEG", "PNG", "WEBP" or "MPO" for a photo, else None. Header only."""
    try:
        return open_photo(data).format
    except BadPhoto:
        return None
