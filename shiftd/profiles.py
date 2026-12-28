"""Build the .mobileconfig that hides apps.

Same shape as shiftlab/profiles.py, with one difference that matters for a
daemon rather than a harness: every identifier is derived deterministically
from the blocklist name. iOS replaces a profile when the
incoming PayloadIdentifier matches an installed one, so a stable identifier
means "install" is an upsert. A random identifier per build would stack
duplicate profiles in Settings every reconcile.

The bundle list and settings can change between builds while the identifier
stays put. The top level PayloadUUID is derived from the content, and the phone
reports it back in `profile list`, so the engine can tell exactly which version
is installed.
"""
from __future__ import annotations

import os
import plistlib
import uuid
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

BASE_ID = "com.shiftd"

# Fixed namespace so uuid5 output is stable across machines and runs.
_NS = uuid.UUID("6f5e6b2e-9f37-5f61-9d6c-7f2a1c0b4d11")


def identifier_for(blocklist: str) -> str:
    """Top level PayloadIdentifier for a blocklist. Stable by design."""
    return f"{BASE_ID}.block.{blocklist}"


def payload_identifier_for(blocklist: str) -> str:
    return f"{identifier_for(blocklist)}.restrictions"


def _uuid_for(identifier: str) -> str:
    return str(uuid.uuid5(_NS, identifier)).upper()


def build(
    blocklist: str,
    bundle_ids: Sequence[str],
    *,
    removal_disallowed: bool = True,
    organization: str = "shiftd",
    display_name: Optional[str] = None,
    removal_password: str = "",
) -> Tuple[bytes, str]:
    """Return (plist bytes, content UUID) for one blocklist."""
    if not bundle_ids:
        raise ValueError(f"blocklist {blocklist!r} is empty, refusing to build an empty block")
    ordered: List[str] = sorted(set(bundle_ids))
    top_id = identifier_for(blocklist)
    payload_id = payload_identifier_for(blocklist)

    payload = {
        "PayloadType": "com.apple.applicationaccess",
        "PayloadVersion": 1,
        "PayloadIdentifier": payload_id,
        "PayloadUUID": _uuid_for(payload_id),
        "PayloadDisplayName": display_name or f"shiftd {blocklist}",
        # Supervised devices only. Unsupervised, iOS accepts the profile and
        # ignores the key, which is check 06 in the harness.
        "blockedAppBundleIDs": ordered,
    }
    contents = [payload]
    if removal_password:
        removal_id = f"{top_id}.removal"
        contents.append(
            {
                "PayloadType": "com.apple.profileRemovalPassword",
                "PayloadVersion": 1,
                "PayloadIdentifier": removal_id,
                "PayloadUUID": _uuid_for(removal_id),
                "PayloadDisplayName": "Profile Removal Password",
                "RemovalPassword": removal_password,
            }
        )
    doc = {
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": top_id,
        "PayloadDisplayName": display_name or f"shiftd: {blocklist}",
        "PayloadDescription": f"{len(ordered)} apps hidden by shiftd",
        "PayloadOrganization": organization,
        "PayloadScope": "System",
        "PayloadRemovalDisallowed": bool(removal_disallowed),
        "PayloadContent": contents,
    }
    digest = _uuid_for(plistlib.dumps(doc).decode("utf-8"))
    doc["PayloadUUID"] = digest
    return plistlib.dumps(doc), digest


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return path


def build_to(
    directory: Path,
    blocklist: str,
    bundle_ids: Sequence[str],
    *,
    removal_disallowed: bool = True,
    organization: str = "shiftd",
    removal_password: str = "",
) -> Tuple[Path, str]:
    """Build and write. Filename is stable so the directory does not grow."""
    data, digest = build(
        blocklist,
        bundle_ids,
        removal_disallowed=removal_disallowed,
        organization=organization,
        removal_password=removal_password,
    )
    path = write(directory / f"{blocklist}.mobileconfig", data)
    return path, digest
