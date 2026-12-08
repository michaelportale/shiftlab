"""The self-expiring test profile (check 12)."""
from __future__ import annotations

import plistlib
import unittest
from datetime import datetime, timedelta, timezone

from shiftlab import profiles


class ExpiringProfileTest(unittest.TestCase):
    def test_sets_both_expiry_keys_to_the_same_moment(self) -> None:
        before = datetime.now(timezone.utc)
        data, when = profiles.expiring_profile(6)
        doc = plistlib.loads(data)
        self.assertEqual(doc["DurationUntilRemoval"], 360.0)
        # plistlib reads dates back as naive UTC.
        self.assertEqual(doc["RemovalDate"], when.replace(tzinfo=None, microsecond=0))
        self.assertLess(abs(when - (before + timedelta(minutes=6))), timedelta(seconds=5))
        self.assertFalse(doc["PayloadRemovalDisallowed"])
        self.assertEqual(doc["PayloadContent"][0]["PayloadType"], "com.apple.webClip.managed")


if __name__ == "__main__":
    unittest.main()
