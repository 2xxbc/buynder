"""A button that says Choose or Upload must let a phone pick a saved photo: no file input in the frontend may carry `capture`
(on an iPhone, capture opens only the camera)."""
import os
import re
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "src")


class FileInputsAllowSavedPhotos(unittest.TestCase):
    def test_no_file_input_has_capture(self):
        found = 0
        for root, _, names in os.walk(SRC):
            for n in names:
                if not n.endswith((".jsx", ".js")):
                    continue
                text = open(os.path.join(root, n), encoding="utf-8").read()
                for tag in re.findall(r"<input\b.*?/>", text, re.S):          # up to the self-closing end (onChange arrows contain a '>')
                    if not re.search(r"type=[\"']file[\"']", tag):
                        continue
                    found += 1
                    self.assertNotIn("capture", tag, f"{n}: a file input with capture only opens the camera on an iPhone")
        self.assertGreaterEqual(found, 2)        # the grade check and the price scan


if __name__ == "__main__":
    unittest.main()
