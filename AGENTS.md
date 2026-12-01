# Agent rules

These apply to every agent, local or cloud. Keep this file under 40 lines; it is rules, not notes.

## Where things go
- Plans, specs, handoffs, ideation, reviews and other working notes go in `.work/` (git-ignored). This overrides any skill's default, including `docs/superpowers/`. Never put them in `docs/` or the repo root.
- `docs/` holds only `ARCHITECTURE.md`, `CHANGELOG.md` (dated, append-only history of progress and decisions) and `adr/` where it exists. Update them when work lands; add nothing else to `docs/` unless asked. Existing reference docs and runbooks (see the allowlist in `.gitignore`) stay as they are.
- Never commit agent state or rule files other than this one: `CLAUDE.md`, `.claude/`, `.codex/`, `.serena/`, `.impeccable/`, `.superpowers/`, `.agents/`.

## Privacy
- Never commit personal information: real names, emails, phone numbers, account or league IDs, friends' names, transcripts, health data, or absolute home-folder paths. Use placeholders and synthetic fixtures.
- Never commit secrets. Read them from the environment; keep `.env*` out of git.
- Commit as a GitHub noreply address, never a personal email.
- Commits are privacy-checked (secrets, personal denylist, docs paths). If a check fails, fix the content; never bypass it.

## This project
- Build/test: `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`; tests: `python3 -m unittest discover -s tests` (transport mocked, no phone needed).
- Public repo, history was redacted. Never commit device UDIDs, serials, org names, supervision identities, keybags, `results/` output, app inventories or `/Users/<name>` paths; use `/Users/YOU` and `REDACTED`.
- `shiftd/transport.py` is the only module that touches the phone; everything else stays testable without hardware.
- Never treat exit code 0 from `pymobiledevice3` as proof (see `docs/FINDINGS.md`); check output or re-list device state.
- Locked shifts must never end early: keep the monotonic-budget logic in `shiftd/state.py` and `engine.py` intact.
