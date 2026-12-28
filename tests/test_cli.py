"""Tests for shiftd.cli (transport and config mocked, no phone needed)."""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Optional, Tuple
from unittest import mock

from shiftd import cli
from shiftd.state import StateStore
from shiftd.transport import TransportResult
from tests.support import FakeClock, FakeTransport, make_config
from tests.test_engine import SLEEP_RULE, WORKDAY_RULE


class CliTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="shiftd-cli-"))
        self.state = self.dir / "state.json"
        self.config = make_config()
        self.phone = FakeTransport()

        for target, replacement in (
            ("shiftd.cli.load_config", lambda _path=None: self.config),
            ("shiftd.cli.Transport", lambda **_kwargs: self.phone),
            ("shiftd.cli.log.setup", lambda *_a, **_kw: None),
        ):
            patcher = mock.patch(target, side_effect=replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv: str) -> Tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = cli.main(["--state", str(self.state), *argv])
        return code, buf.getvalue()

    def is_locked(self) -> bool:
        lock_path = self.state.with_suffix(self.state.suffix + ".lock")
        if not lock_path.exists():
            return False
        with open(lock_path, "a+") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return False

    def test_state_is_locked_from_load_to_save(self):
        seen = {}
        orig_load = StateStore.load
        orig_save = StateStore.save

        def wrapped_load(store_self):
            seen["load"] = self.is_locked()
            return orig_load(store_self)

        def wrapped_save(store_self):
            seen["save"] = self.is_locked()
            return orig_save(store_self)

        with mock.patch.object(StateStore, "load", wrapped_load), mock.patch.object(
            StateStore, "save", wrapped_save
        ):
            code, out = self.run_cli("shift", "social", "--for", "90m", "--locked")
        self.assertEqual(code, cli.EXIT_OK, out)
        self.assertEqual(seen, {"load": True, "save": True})
        self.assertFalse(self.is_locked())

    def test_read_only_commands_work_while_a_pass_holds_the_lock(self):
        with StateStore(self.state).lock():
            code, _ = self.run_cli("status")
        self.assertEqual(code, cli.EXIT_OK)

    def test_status_leaves_a_corrupt_state_file_alone(self):
        self.state.write_text("{ not json")
        self.run_cli("status")
        self.assertEqual(self.state.read_text(), "{ not json")

    def test_unshift_is_refused_while_locked(self):
        self.run_cli("shift", "social", "--for", "90m", "--locked")
        code, out = self.run_cli("unshift")
        self.assertEqual(code, cli.EXIT_LOCKED)
        self.assertIn("refused", out)

    def at(self, when: str, rule) -> None:
        clock = FakeClock()
        clock.set_local(when)
        self.config = make_config([rule])
        patcher = mock.patch("shiftd.cli.SystemClock", return_value=clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unshift_before_the_first_pass_still_skips_the_window(self):
        self.at("2026-09-15 09:00", WORKDAY_RULE)
        code, out = self.run_cli("unshift")
        self.assertEqual(code, cli.EXIT_OK, out)
        self.assertIn("skipped the rest of 'workday'", out)
        self.run_cli("reconcile")
        self.assertEqual(self.phone.installed, set())

    def test_unshift_before_the_first_pass_does_not_claim_to_skip_a_locked_window(self):
        self.at("2026-09-15 22:30", SLEEP_RULE)
        _, out = self.run_cli("unshift")
        self.assertIn("nothing to unshift", out)
        self.assertIn("target: social via sleep locked", out)


class DoctorTest(CliTest):
    def doctor(
        self,
        keybag: Optional[str] = "/k.pem",
        supervised: bool = True,
        agent: str = "com.shiftd.agent",
        version_code: int = 0,
    ) -> Tuple[int, str]:
        self.config = dataclasses.replace(self.config, keybag=Path(keybag) if keybag else None)

        def fake_run(argv, **_kwargs):
            if argv[0] == "launchctl":
                return subprocess.CompletedProcess(argv, 0, stdout=agent, stderr="")
            return subprocess.CompletedProcess(argv, version_code, stdout="11.12.5", stderr="")

        with mock.patch("shiftd.cli.subprocess.run", side_effect=fake_run), mock.patch.object(
            self.phone,
            "is_supervised",
            return_value=TransportResult(True, "fake", supervised),
        ):
            return self.run_cli("doctor")

    def test_healthy_setup_passes(self):
        code, out = self.doctor()
        self.assertEqual(code, cli.EXIT_OK, out)

    def test_each_broken_piece_fails(self):
        for broken in (
            {"keybag": None},
            {"supervised": False},
            {"agent": ""},
            {"version_code": 1},
        ):
            with self.subTest(**broken):
                code, out = self.doctor(**broken)
                self.assertEqual(code, cli.EXIT_FAIL, out)

    def test_absent_phone_is_not_a_failure(self):
        self.phone.reachable_flag = False
        code, out = self.doctor()
        self.assertEqual(code, cli.EXIT_OK, out)


if __name__ == "__main__":
    unittest.main()
