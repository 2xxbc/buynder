"""eventually() waits for a late answer, and still FAILS (returns the false value) when it never comes: no check is weakened.  python tests/browser/waits_selftest.py"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from waits import eventually  # noqa: E402

t0 = time.time()
assert eventually(lambda: time.time() - t0 > 0.6, seconds=3) is True, "a value that turns true after 0.6 s must pass"
assert eventually(lambda: False, seconds=0.5) is False, "a value that never turns true must still fail"
assert eventually(lambda: 5 == 4, seconds=0.3) is False
assert eventually(lambda: [1, 2] , seconds=0.3) == [1, 2]
print("ok")
