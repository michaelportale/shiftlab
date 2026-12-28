"""The only module that talks to the phone.

Every operation runs one checked `python -m pymobiledevice3` CLI command
matched to pymobiledevice3 11.12.5. Every call returns a TransportResult.
Nothing here raises for a device that is not there: an iPhone that is off,
asleep, off the network, or unplugged is the normal case, not an error.
`unreachable=True` says "try again later", `ok=False` with `unreachable=False`
says "this failed for a real reason, look at .error".
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from . import log

CLI = "cli"
DRY_RUN = "dry-run"

PMD3_CLI: List[str] = [sys.executable, "-m", "pymobiledevice3"]

DEFAULT_TIMEOUT = 120

# Substrings at the tail of stderr (or stdout when stderr is empty) that mean
# "the phone is not here right now" rather than a real failure.
_UNREACHABLE_MARKERS: Tuple[str, ...] = (
    "device not found:",
    "device is not connected",
    "connection was terminated abruptly",
    "failed to connect to service port",
    "failed to connect to usbmuxd socket",
    "device is password protected",
    "timed out after",
)

_LOG = log.get("transport")


def _looks_unreachable(text: str) -> bool:
    tail = (text or "")[-1000:].lower()
    return any(marker in tail for marker in _UNREACHABLE_MARKERS)


@dataclass
class TransportResult:
    ok: bool
    via: str
    data: Any = None
    error: str = ""
    unreachable: bool = False

    def __bool__(self) -> bool:
        return self.ok

    def summary(self) -> str:
        if self.ok:
            return f"ok via {self.via}"
        if self.unreachable:
            return f"device unreachable via {self.via}: {self.error or 'no detail'}"
        return f"failed via {self.via}: {self.error or 'no detail'}"


@dataclass
class Transport:
    """Device access. Construct once per process."""

    udid: Optional[str] = None
    keybag: Optional[Path] = None
    dry_run: bool = False
    timeout: int = DEFAULT_TIMEOUT

    # -- public API --------------------------------------------------------

    def device_info(self) -> TransportResult:
        """Lockdown info dict. Cheap reachability probe."""
        if self.dry_run:
            return self._dry("device_info", {})
        res = self._run("device_info", ["lockdown", "info"] + self._udid_args())
        if not res.ok:
            return res
        parsed = self._parse_json("device_info", res.data)
        if not parsed.ok:
            return parsed
        if not isinstance(parsed.data, dict):
            return TransportResult(False, CLI, error="device_info: expected JSON object")
        return parsed

    def is_supervised(self) -> TransportResult:
        """data is a bool read from `profile cloud-configuration`."""
        if self.dry_run:
            return self._dry("is_supervised", False)
        res = self._run("is_supervised", ["profile", "cloud-configuration"] + self._udid_args())
        if not res.ok:
            return res
        parsed = self._parse_json("is_supervised", res.data)
        if not parsed.ok:
            return parsed
        if parsed.data is None:
            return TransportResult(True, CLI, False)
        if not isinstance(parsed.data, dict):
            return TransportResult(False, CLI, error="is_supervised: expected JSON object or null")
        return TransportResult(True, CLI, bool(parsed.data.get("IsSupervised", False)))

    def list_profiles(self) -> TransportResult:
        """data maps each installed PayloadIdentifier to its PayloadUUID."""
        if self.dry_run:
            return self._dry("list_profiles", {})
        res = self._run("list_profiles", ["profile", "list"] + self._udid_args())
        if not res.ok:
            return res
        parsed = self._parse_json("list_profiles", res.data)
        if not parsed.ok:
            return parsed
        if not isinstance(parsed.data, dict):
            return TransportResult(False, CLI, error="list_profiles: expected JSON object")
        metadata = parsed.data.get("ProfileMetadata")
        if not isinstance(metadata, dict):
            return TransportResult(False, CLI, error="list_profiles: missing ProfileMetadata")
        uuids = {
            str(identifier): str((meta or {}).get("PayloadUUID", "")).upper()
            for identifier, meta in sorted(metadata.items())
        }
        return TransportResult(True, CLI, uuids)

    def install_profile(self, path: Path) -> TransportResult:
        """Install or replace a .mobileconfig silently using the keybag."""
        path = Path(path)
        if self.dry_run:
            return self._dry("install_profile", {"path": str(path)})
        if self.keybag is None:
            return TransportResult(False, CLI, error="cannot install profile without a keybag")
        args = ["profile", "install", str(path), "--keybag", str(self.keybag)] + self._udid_args()
        return self._run("install_profile", args)

    def remove_profile(self, identifier: str) -> TransportResult:
        """Remove a profile by PayloadIdentifier (takes no --keybag)."""
        if self.dry_run:
            return self._dry("remove_profile", {"identifier": identifier})
        args = ["profile", "remove", identifier] + self._udid_args()
        return self._run("remove_profile", args)

    # -- internals ---------------------------------------------------------

    def _udid_args(self) -> List[str]:
        return ["--udid", self.udid] if self.udid else []

    def _dry(self, what: str, data: Any) -> TransportResult:
        _LOG.info(log.kv("transport.dry_run", call=what))
        return TransportResult(True, DRY_RUN, data)

    def _parse_json(self, what: str, text: str) -> TransportResult:
        raw = (text or "").strip()
        if not raw:
            return TransportResult(False, CLI, error=f"{what}: empty output")
        try:
            return TransportResult(True, CLI, json.loads(raw))
        except ValueError as exc:
            return TransportResult(False, CLI, error=f"{what}: invalid JSON ({exc}): {raw[:200]}")

    def _run(self, what: str, args: Sequence[str]) -> TransportResult:
        argv = PMD3_CLI + list(args)
        started = time.monotonic()
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=self.timeout)
        except FileNotFoundError as exc:
            result = TransportResult(False, CLI, error=str(exc))
        except subprocess.TimeoutExpired:
            result = TransportResult(
                False, CLI, error=f"timed out after {self.timeout}s", unreachable=True
            )
        else:
            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            if proc.returncode == 0:
                result = TransportResult(True, CLI, data=out)
            else:
                detail = err or out
                unreachable = _looks_unreachable(detail)
                result = TransportResult(
                    False, CLI, error=detail[-1000:], unreachable=unreachable
                )

        elapsed_ms = int((time.monotonic() - started) * 1000)
        level = _LOG.debug if result.ok else _LOG.info
        level(
            log.kv(
                f"transport.{what}",
                ok=result.ok,
                via=result.via,
                unreachable=result.unreachable,
                ms=elapsed_ms,
                error=result.error[:200] if result.error else "-",
            )
        )
        return result
