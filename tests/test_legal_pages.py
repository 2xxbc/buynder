"""The Privacy and Terms pages have no unfilled [square bracket] placeholder, and name the contact address."""
import os
import re
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "src")


def page(*parts):
    """The file without its comments (a comment is not on the page)."""
    with open(os.path.join(SRC, *parts), encoding="utf-8") as f:
        text = f.read()
    return re.sub(r"(?m)^\s*//.*$|\{/\*.*?\*/\}", "", text)


class LegalPages(unittest.TestCase):
    def test_no_square_bracket_placeholder(self):
        for parts in (("pages", "Privacy.jsx"), ("pages", "Terms.jsx"), ("components", "LegalPage.jsx")):
            # words in square brackets on one line, e.g. [your name] or [date]
            self.assertEqual(re.findall(r"\[[A-Za-z][^\[\]\n'{}]*\]", page(*parts)), [], parts[-1])

    def test_contact_and_date(self):
        for name in ("Privacy.jsx", "Terms.jsx"):
            text = page("pages", name)
            self.assertIn("support@buyndermarket.com", text, name)
            self.assertIn('updated="December 29, 2026"', text, name)


if __name__ == "__main__":
    unittest.main()
