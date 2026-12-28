# Changelog

Newest first.

## 2026-12-28 - Audit fixes for shiftd
- Why: an audit found that `shiftd` reported success without contacting the phone (unawaited async library calls, unverified exit-0 writes, silent fallback without keybag), could end locked shifts early (idle time charged to new shifts, unlocked shifts blocking locked windows, config edits shrinking locked blocklists, concurrent state writes), and had stale docs and untested CLI/transport/config paths.
- Rewrote `shiftd/transport.py` to run one checked `pymobiledevice3` CLI command per operation (pinned to `pymobiledevice3==11.12.5`) and tightened unreachable-device matching.
- Verified every profile install and removal by listing profiles again afterwards.
- Fixed shift budget charging at start and DST window math; locked schedule windows now supersede unlocked shifts, and `unshift` skips the rest of open unlocked windows.
- Snapshotted locked shift `bundle_ids` so config edits can add apps but never shrink or release a locked shift; added exclusive `flock` locking on `<state>.lock` from load to save.
- Validated keybag PEM format at startup, removed dead options/scripts (`reassert`, `override_phrase`, `tools/make_keybag.sh`), added optional `[daemon].removal_password` with `0600` profile files, fixed `doctor` exit codes and supervision check, added a CI workflow for `unittest`, and aligned the docs and emergency exit.
- Review follow-up: a locked shift keeps the removal settings it started with; installs are verified by a content-derived `PayloadUUID`, not just the identifier; `unshift` saves its skip even before the first pass of a window; a skip recorded with a wrong clock no longer outlives its window.
- Still not run end to end against a real phone; hardware verification remains with the owner.

## 2026-12-22 - Stop hook warnings
- Why: a live test showed two silent gaps. After blocking once, the Stop hook skipped its checks on the next stop, and a missing tool or environment skipped them with no visible message.
- The next stop now runs the checks again. It never blocks twice in a row, so it cannot loop, but the user sees a warning if a check still fails or was skipped.

## 2026-12-22 - Codex follows the Claude rules
- Why: Codex had none of this repository's own deny rules or end-of-turn checks.
- Codex now follows the same rules as Claude: `.codex/config.toml` runs `.claude/hooks/codex-guard.py`, which applies the deny list in `.claude/settings.json`, and the same Stop checks.
- The Codex sandbox also denies signing and device key files.
- Added an MIT `LICENSE`, and two research drafts from September in `docs/plans/`.
- Corrected the README test count (51) and the old `Personal-Projects` paths.
- Replaced em dashes in prose, comments and headings.

## 2026-12-21 - Shared Claude settings and Stop hook
- Why: without a `CLAUDE.md`, Claude Code never loaded `AGENTS.md`, and nothing stopped an agent from reading device keys or ending a turn with failing tests.
- Added `CLAUDE.md`, `.claude/settings.json` and a Stop hook that runs the unit suite on changed code.
- `.gitignore` covers env files, scrap and personal agent files itself instead of relying on a global ignore file.
- `tools/preflight.sh` exits if it cannot enter the repository folder.

## 2026-12-08 - Profile self-expiry check
- Phase 1 check 12 installs a web-clip profile with `RemovalDate` and `DurationUntilRemoval` a few minutes out and asks whether iOS removes it on its own. If it does, the 07:00 unblock needs no Mac. Neither key is supervised-only, so it runs on an unsupervised phone.

## 2026-11-19 - LaunchAgent placeholder paths
- The plist uses `/Users/YOU` placeholders; README and DAEMON.md say how to fill them in.

## 2026-11-18 - Honest README status
- README states real status: never run end to end; harness verified on a real iPhone, daemon not yet driven a phone, 50 unit tests with the phone mocked.
- FINDINGS heading renamed to "Verified component by component".

## 2026-09-17 - Fresh setup checklist, preflight, restore inventory
- Added the fresh-setup checklist (Prepare with Supervise, skip restore, rely on iCloud) after finding that any post-setup restore reverts supervision.
- Added `tools/preflight.sh` and `tools/inventory.py`, which generates a per-device restore checklist (the generated output is no longer tracked).

## 2026-09-16 - Identifier redaction
- History rewritten to redact device and organization identifiers from tracked files; config example uses placeholders.

## 2026-09-16 - shiftd daemon
- Added `shiftd`: config, state, profile builder, transport, engine, CLI, launchd agent and unit tests.
- Decisions: locked shifts count a monotonic budget, reconcile is idempotent with stable profile identifiers, an unreachable phone is a retry not an error, only `transport.py` touches the phone.
- Emergency exit is Mac-side `profile remove`; recovery and bundle-id references documented.

## 2026-09-16 - ShiftLab verification harness and hardware findings
- Added the `shiftlab` harness (phase 1 and phase 2) and the supervision runbook.
- Phase 1 on an unsupervised iPhone 16 (iOS 26): profile install only stages and needs a tap; `blockedAppBundleIDs` is silently ignored; `PayloadRemovalDisallowed` buys one passcode prompt; uninstall over lockdown works with no prompt. Conclusion: supervision (and the erase) is required for unattended flips.
- Keybag format resolved from pymobiledevice3 source; `tools/verify_keybag.py` replays the handshake offline; `.p12` conversion moved to Python after `openssl -clcerts` dropped the certificate.
- After supervising, `profile install --keybag` installed silently, the profile had no Remove button, apps were hidden, and plain `profile remove` removed it from the Mac.
- A Finder restore after supervising reverted supervision, which led to the fresh-setup path.
