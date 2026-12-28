"""Tests for shiftd.cli (transport and config mocked, no phone needed)."""
from __future__ import annotations

import contextlib
import fcntl
import io
import tempfile
import unittest
from pathlib import Path
from typing import Tuple
from unittest import mock

from shiftd import cli
from shiftd.state import StateStore
from tests.support import FakeTransport, make_config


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


if __name__ == "__main__":
    unittest.main()
