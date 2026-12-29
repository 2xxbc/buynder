"""scripts/check_known_holes.py with a stand-in for api.osv.dev."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import check_known_holes as holes  # noqa: E402


def vuln(vid, name, eco, *spans, aliases=()):
    events = [e for introduced, fixed in spans for e in ([{"introduced": introduced}] + ([{"fixed": fixed}] if fixed else []))]
    return {"id": vid, "aliases": list(aliases), "affected": [{"package": {"ecosystem": eco, "name": name},
                                                               "ranges": [{"events": events}]}]}


DB = {"GHSA-1": vuln("GHSA-1", "vite", "npm", ("6.0.0", "6.4.2"), ("8.0.0", "8.3.7"), aliases=["CVE-1"]),
      "PYSEC-1": vuln("PYSEC-1", "vite", "npm", ("8.0.0", "8.3.6"), aliases=["CVE-1"]),
      "GHSA-2": vuln("GHSA-2", "vite", "npm", ("0", "8.10.0")),
      "GHSA-3": vuln("GHSA-3", "Some_Lib", "PyPI", ("0", None))}
HITS = {("npm", "vite", "8.3.5"): ["PYSEC-1", "GHSA-1", "GHSA-2"], ("PyPI", "some-lib", "1.0"): ["GHSA-3"]}


class LastAffected(unittest.TestCase):
    def test_a_hole_with_only_a_last_affected_version(self):
        only = {"affected": [{"package": {"ecosystem": "PyPI", "name": "p"}, "ranges": [
            {"type": "GIT", "events": [{"introduced": "0"}, {"fixed": "99abc"}]},
            {"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"last_affected": "13.0.0"}]}]}]}
        self.assertEqual(holes.fixed_in(only, "PyPI", "p", "12.2.0"), (True, "13.0.0"))
        self.assertIsNone(holes.fixed_in(only, "PyPI", "p", "13.1.0"))
        self.assertEqual(holes.needed([(False, "13.0.0"), (True, "13.0.0"), (False, "12.3")]), "newer than 13.0.0")
        self.assertEqual(holes.needed([(False, "13.1"), (True, "13.0.0")]), "13.1")
        self.assertIsNone(holes.needed([(False, "1"), None]))


class Osv:
    def __init__(self):
        self.sent = []

    def __call__(self, path, body=None):
        self.sent.append((path, body))
        if path == "/querybatch":
            return {"results": [{"vulns": [{"id": i} for i in HITS.get((q["package"]["ecosystem"], q["package"]["name"], q["version"]), [])]}
                                for q in body["queries"]]}
        return DB[path.rsplit("/", 1)[1]]


class KnownHoles(unittest.TestCase):
    def test_reports_the_version_that_fixes_them_all(self):
        osv = Osv()
        found = holes.check({("npm", "vite", "8.3.5"), ("PyPI", "some-lib", "1.0"), ("PyPI", "fine", "2.0")}, ask=osv)
        self.assertEqual(found, [("PyPI", "some-lib", "1.0", ["GHSA-3"], None),
                                 ("npm", "vite", "8.3.5", ["GHSA-1", "GHSA-2"], "8.10.0")])    # 8.10 is newer than 8.3.7
        line = holes.summary_line(found)
        self.assertIn("vite 8.3.5 -> 8.10.0", line)
        self.assertIn("no fix yet", line)

    def test_only_names_and_versions_are_sent(self):
        osv = Osv()
        holes.check({("npm", "vite", "8.3.5")}, ask=osv)
        self.assertEqual(osv.sent[0], ("/querybatch", {"queries": [{"package": {"ecosystem": "npm", "name": "vite"}, "version": "8.3.5"}]}))

    def test_reads_the_lock_file_and_this_python(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "lock.json")
            with open(path, "w") as f:
                json.dump({"packages": {"": {"version": "0"}, "node_modules/a": {"version": "1.0.0"},
                                        "node_modules/x/node_modules/@s/b": {"version": "2.0.0"}}}, f)
            self.assertEqual(holes.npm_packages(path), {("npm", "a", "1.0.0"), ("npm", "@s/b", "2.0.0")})
        self.assertIn("flask", {n for _, n, _ in holes.python_packages(sys.executable)})

    def test_a_check_that_fails_says_so(self):
        real = holes.installed
        holes.installed = lambda: (_ for _ in ()).throw(OSError("offline"))
        try:
            self.assertIn("could not check", holes.summary_line())
        finally:
            holes.installed = real


if __name__ == "__main__":
    unittest.main()
