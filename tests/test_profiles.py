"""The self-expiring test profile (check 12)."""
from __future__ import annotations

import plistlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shiftd import profiles as shiftd_profiles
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


class ShiftdProfileTest(unittest.TestCase):
    def test_removal_password_payload_is_only_added_when_set(self):
        plain, _ = shiftd_profiles.build("social", ["com.a"])
        self.assertEqual(len(plistlib.loads(plain)["PayloadContent"]), 1)
        data, _ = shiftd_profiles.build("social", ["com.a"], removal_password="horse")
        payload = plistlib.loads(data)["PayloadContent"][1]
        self.assertEqual(payload["PayloadType"], "com.apple.profileRemovalPassword")
        self.assertEqual(payload["RemovalPassword"], "horse")

    def test_digest_changes_with_anything_in_the_profile(self):
        digests = {
            shiftd_profiles.build("social", ["com.a"], **kwargs)[1]
            for kwargs in (
                {},
                {"removal_password": "x"},
                {"removal_disallowed": False},
                {"organization": "o"},
            )
        }
        self.assertEqual(len(digests), 4)
        self.assertEqual(
            shiftd_profiles.build("social", ["com.b", "com.a"]),
            shiftd_profiles.build("social", ["com.a", "com.b"]),
        )

    def test_profile_uuid_identifies_its_content(self):
        first, digest = shiftd_profiles.build("social", ["com.a"])
        second, _ = shiftd_profiles.build("social", ["com.a", "com.b"])
        first, second = plistlib.loads(first), plistlib.loads(second)
        self.assertEqual(first["PayloadIdentifier"], second["PayloadIdentifier"])
        self.assertNotEqual(first["PayloadUUID"], second["PayloadUUID"])
        self.assertEqual(first["PayloadUUID"], digest)

    def test_profile_file_is_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            for _ in range(2):
                path, _ = shiftd_profiles.build_to(Path(tmp), "social", ["com.a"])
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                path.chmod(0o644)  # the second build must fix an existing file


if __name__ == "__main__":
    unittest.main()
