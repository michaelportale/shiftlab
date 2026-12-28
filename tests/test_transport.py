"""Tests for shiftd.transport (subprocess mocked, no phone needed)."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from shiftd.transport import PMD3_CLI, Transport

PROFILE = Path("/tmp/social.mobileconfig")
KEYBAG = Path("/tmp/keybag.pem")


class TransportTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("shiftd.transport.subprocess.run")
        self.run_mock = patcher.start()
        self.addCleanup(patcher.stop)
        self.reply()
        self.transport = Transport(udid="UDID", keybag=KEYBAG)

    def reply(self, code: int = 0, out: str = "", err: str = "") -> None:
        self.run_mock.return_value = subprocess.CompletedProcess(
            args=[], returncode=code, stdout=out, stderr=err
        )

    def sent(self):
        calls = []
        for call in self.run_mock.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[: len(PMD3_CLI)], PMD3_CLI)
            calls.append(argv[len(PMD3_CLI) :])
        return calls

    def test_install_sends_the_keybag(self):
        self.assertTrue(self.transport.install_profile(PROFILE).ok)
        self.assertEqual(
            self.sent(),
            [["profile", "install", str(PROFILE), "--keybag", str(KEYBAG), "--udid", "UDID"]],
        )

    def test_failed_install_is_not_retried_without_the_keybag(self):
        self.reply(1, err="ProfileError: invalid response")
        result = self.transport.install_profile(PROFILE)
        self.assertFalse(result.ok)
        self.assertFalse(result.unreachable)
        self.assertEqual(self.run_mock.call_count, 1)

    def test_install_without_a_keybag_is_refused(self):
        self.transport.keybag = None
        self.assertFalse(self.transport.install_profile(PROFILE).ok)
        self.run_mock.assert_not_called()

    def test_remove_never_sends_the_keybag(self):
        self.transport.remove_profile("com.shiftd.block.social")
        self.assertEqual(
            self.sent(),
            [["profile", "remove", "com.shiftd.block.social", "--udid", "UDID"]],
        )

    def test_list_returns_the_uuid_of_each_installed_profile(self):
        metadata = {"com.b": {"PayloadUUID": "B-1"}, "com.a": {}}
        self.reply(out=json.dumps({"ProfileMetadata": metadata, "Status": "Acknowledged"}))
        self.assertEqual(self.transport.list_profiles().data, {"com.a": "", "com.b": "B-1"})

    def test_unreadable_list_is_a_failure_not_an_empty_phone(self):
        for out in ("", "not json", "[]", "{}"):
            with self.subTest(out=out):
                self.reply(out=out)
                self.assertFalse(self.transport.list_profiles().ok)

    def test_supervision_comes_from_cloud_configuration(self):
        for out, expected in (
            ('{"IsSupervised": true}', True),
            ('{"IsSupervised": false}', False),
            ("null", False),
        ):
            with self.subTest(out=out):
                self.reply(out=out)
                self.assertIs(self.transport.is_supervised().data, expected)
        self.assertEqual(self.sent()[0], ["profile", "cloud-configuration", "--udid", "UDID"])

    def test_missing_phone_is_unreachable(self):
        for err in (
            "ERROR Device not found: usbmux has no device matching udid UDID",
            "ERROR Connection was terminated abruptly",
            "ERROR Failed to connect to service port.",
            "ERROR Device is password protected. Please unlock and retry",
        ):
            with self.subTest(err=err):
                self.reply(1, err=err)
                self.assertTrue(self.transport.list_profiles().unreachable)

    def test_real_failures_are_not_mistaken_for_a_missing_phone(self):
        for err in (
            "create_using_usbmux(serial=udid) ... ProfileError: invalid response",
            "ERROR Device is not paired",
        ):
            with self.subTest(err=err):
                self.reply(1, err=err)
                result = self.transport.list_profiles()
                self.assertFalse(result.ok)
                self.assertFalse(result.unreachable)

    def test_timeout_is_unreachable(self):
        self.run_mock.side_effect = subprocess.TimeoutExpired("x", 120)
        self.assertTrue(self.transport.list_profiles().unreachable)

    def test_dry_run_sends_nothing(self):
        dry = Transport(udid="UDID", dry_run=True)
        self.assertEqual(dry.list_profiles().data, {})
        self.assertTrue(dry.install_profile(PROFILE).ok)
        self.assertTrue(dry.remove_profile("com.a").ok)
        self.run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
