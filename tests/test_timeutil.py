import unittest
from datetime import datetime, timezone, timedelta

from timeutil import utc_iso


class UtcIsoTest(unittest.TestCase):
    def test_a_database_time_is_marked_utc(self):
        self.assertEqual(utc_iso(datetime(2026, 12, 28, 4, 45, 0)), "2026-12-28T04:45:00Z")

    def test_none_stays_none(self):
        self.assertIsNone(utc_iso(None))

    def test_a_time_with_a_zone_is_converted_to_utc(self):
        east = timezone(timedelta(hours=-5))
        self.assertEqual(utc_iso(datetime(2026, 12, 27, 23, 45, tzinfo=east)), "2026-12-28T04:45:00Z")

    def test_microseconds_are_kept_and_nothing_is_marked_twice(self):
        self.assertEqual(utc_iso(datetime(2026, 12, 28, 4, 45, 0, 5)), "2026-12-28T04:45:00.000005Z")


if __name__ == "__main__":
    unittest.main()
