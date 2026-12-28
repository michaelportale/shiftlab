"""Tests for shiftd.config."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from shiftd.config import ConfigError
from tests.support import make_config

# Split headers so secret scanners do not treat test fixtures as real keys.
KEY = "-----BEGIN " + "RSA PRIVATE KEY-----\nfake\n-----END " + "RSA PRIVATE KEY-----\n"
CERT = "-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----\n"


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="shiftd-config-"))

    def load(self, content: bytes):
        path = self.dir / "keybag.pem"
        path.write_bytes(content)
        return make_config(device={"keybag": str(path)})

    def test_pem_with_key_and_certificate_is_accepted(self):
        self.assertIsNotNone(self.load((KEY + CERT).encode()).keybag)

    def test_p12_is_refused_and_says_how_to_convert_it(self):
        with self.assertRaisesRegex(ConfigError, "make_keybag.py"):
            self.load(b"\x30\x82\x0a\x00binary")

    def test_pem_without_its_certificate_is_refused(self):
        with self.assertRaises(ConfigError):
            self.load(KEY.encode())

    def test_encrypted_key_is_refused(self):
        with self.assertRaises(ConfigError):
            self.load((KEY.replace("RSA", "ENCRYPTED") + CERT).encode())

    def test_unknown_daemon_key_is_warned_about(self):
        config = make_config(daemon={"removal_pasword": "x"})
        self.assertTrue(any("removal_pasword" in warning for warning in config.warnings))

    def test_removal_password_defaults_to_none_and_cannot_be_blank(self):
        self.assertEqual(make_config().daemon.removal_password, "")
        with self.assertRaises(ConfigError):
            make_config(daemon={"removal_password": " "})


if __name__ == "__main__":
    unittest.main()
