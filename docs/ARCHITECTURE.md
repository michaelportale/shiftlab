# Architecture

## Purpose

ShiftLab is a self-hosted replacement for Shift (shiftyourphone.com) for one
iPhone and one Mac. It does not use Apple's Screen Time API. The phone is
supervised once with Apple Configurator, and the Mac then pushes configuration
profiles over lockdown (USB or Wi-Fi) with `pymobiledevice3`, signed with the
supervision identity. No MDM server, no cloud, no network calls beyond the
local phone link.

Status: the verification harness has run against a real phone; the daemon has
only been exercised with the phone mocked.

## Components

```
shiftlab/   verification harness (interactive, shells out to the pymobiledevice3 CLI)
shiftd/     daemon: schedule, state, reconcile, one pass per minute under launchd
tools/      keybag conversion/verification, preflight checks, app inventory
launchd/    LaunchAgent plist template (paths use /Users/YOU placeholders)
tests/      unittest suite for shiftd (engine, state, config, transport, profiles, CLI) with a fake transport
```

### shiftlab (harness)
- `runner.py` runs commands, prompts for what the phone actually did, and
  records results; `checks.py` is phase 1 (transport, inventory, uninstall,
  profile install, removability, supervision gate, wireless); `phase2.py` is
  the post-supervision checks (keybag silent install, blocked apps hidden,
  removal resistance).
- Output goes to `results/` (git-ignored: it contains device identifiers).

### shiftd (daemon)
- `cli.py` argument parsing and output (`doctor`, `status`, `shift`, `unshift`,
  `reconcile`). `config.py` loads and strictly validates TOML.
- `engine.py` `reconcile()` derives desired state from config, state and clock
  and moves the phone one step toward it.
- `state.py` persists the current shift in one atomically written JSON file,
  locked from load to save for mutating commands.
- `profiles.py` builds the `com.apple.applicationaccess` `.mobileconfig` with
  `blockedAppBundleIDs`; identifiers are derived from the blocklist name so
  install is an upsert, and the top level UUID from the content so the phone
  reports which version it has.
- `transport.py` is the only module that talks to the phone: one pymobiledevice3
  command per operation, confirmed by listing profiles again; returns results
  instead of raising for an unreachable phone.

## Data flow

1. launchd runs `shiftd reconcile` every 60 seconds.
2. Engine loads config and state, decides IDLE or SHIFTED (schedule windows,
   manual `shift`, locked flag, remaining budget).
3. Transport lists profiles on the phone and compares presence and content
   hash. Writes happen only on a difference or an unconfirmed apply.
4. State records applied/attempts/last error; history is appended to the log.

## Key decisions and constraints

- Supervision is load-bearing. Verified on hardware: unsupervised, profile
  install only stages (needs a tap), `blockedAppBundleIDs` is silently ignored,
  and `PayloadRemovalDisallowed` holds only until a passcode prompt.
- Supervised plus keybag (`escalate()`) installs silently, and the profile has
  no Remove button on the phone. Removal from the Mac is a plain
  `pymobiledevice3 profile remove <identifier>`; this asymmetry is the
  emergency exit.
- A keybag is one PEM file: unencrypted private key plus certificate.
  `tools/make_keybag.py` converts a Configurator `.p12` in Python because
  `openssl -clcerts` silently drops the certificate.
- Restoring a backup after supervising reverts supervision (Finder and
  Configurator alike). The certain path is Prepare, skip restore, let iCloud
  repopulate.
- Locked shifts count down a monotonic budget in seconds, not a wall-clock
  deadline, so clock changes do not release them. This is a commitment device,
  not tamper-proof: the owner of the Mac can delete the state file and remove
  the profile.
- Reconcile is idempotent and re-asserts the profile when the phone returns;
  an unreachable phone is a normal retry condition.
- Exit code 0 from the pymobiledevice3 CLI is not evidence (uninstall of a
  nonexistent id and unsupervised profile install both exit 0).
- Pin `pymobiledevice3==11.12.5`: `transport.py` matches this version's CLI
  flags, JSON shapes and error text.
- Pin `cryptography<52`: Apple `.p12` files parse only via a BER fallback that
  may become an error.

## Build, test, run

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python3 -m unittest discover -s tests     # shiftd tests, phone mocked
python -m shiftlab [--phase 2] [--only NN] # harness, needs the phone
python -m shiftd doctor | status | --dry-run reconcile
```

Config: copy `shiftd/config.example.toml` to `~/.config/shiftd/config.toml`.
LaunchAgent setup is in `DAEMON.md`.

## Agent tooling
- `CLAUDE.md` imports `AGENTS.md`, so Claude Code and other agents read the same rules.
- `.claude/settings.json` (shared) denies reading device keys, `results/` and env files, and running `launchctl`, `pymobiledevice3` or `tools/preflight.sh`: anything that touches the phone stays with the owner. Personal overrides go in the git-ignored `.claude/settings.local.json`.
- `Stop` runs `.claude/hooks/stop-checks.sh` on everything the branch changed since `origin/main`: a syntax check and the full unit suite for Python, `bash -n` and shellcheck for shell. A failure goes back to Claude once. If it still fails on the next stop, or a check was skipped, the user sees a warning.

## Further reading (operational docs)

`SUPERVISION-RUNBOOK.md` (backup, supervise, identity), `FRESH-SETUP-CHECKLIST.md`,
`DAEMON.md` (state machine, failure modes, launchctl), `RECOVERY.md` (emergency
unshift, dead Mac, lost identity), `BUNDLE-IDS.md` (verified blocklist ids),
`FINDINGS.md` (hardware-verified results).
