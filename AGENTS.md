# Agent rules

These apply to every agent, local or cloud. Keep this file under 40 lines; it is rules, not notes.

## Where things go
- `.work/` = scrap: brainstorms, session notes, drafts. Git-ignored; it lives and dies with the session. This overrides any skill's default, including `docs/superpowers/`.
- `docs/` = real docs: `ARCHITECTURE.md`, `CHANGELOG.md` (dated, append-only history of progress and decisions), `docs/adr/`. Update them when work lands.
- `docs/plans/` = committed plans and handoffs meant for the next session or another agent. Dated filenames (`YYYY-MM-DD-topic.md`). Delete or move to `docs/adr/` once done.
- Commit shared agent files (`CLAUDE.md`, the repo-root `.claude/`). Never commit personal or machine files: `CLAUDE.local.md`, `.claude/settings.local.json`, `.claude/worktrees/`, `.claude/launch.json`, or other tools' run state (`.superpowers/`, caches). Shared tool config is committed: `.codex/config.toml`, `.serena/project.yml`, and Impeccable's `config.json`, `design.json` and `surfaces/`.

## Privacy
- Never commit personal information: real names, emails, phone numbers, account or league IDs, friends' names, transcripts, health data, or absolute home-folder paths. Use placeholders and synthetic fixtures.
- Never commit secrets. Read them from the environment; keep `.env*` out of git.
- Commit as a GitHub noreply address, never a personal email.
- Commits are privacy-checked (secrets, personal denylist, docs paths). If a check fails, fix the content; never bypass it.

## This project
- Build/test: `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt`; tests: `python3 -m unittest discover -s tests` (transport mocked, no phone needed); one file: `python3 -m unittest tests.test_engine`. No formatter, linter or typechecker.
- Public repo, history was redacted. Never commit device UDIDs, serials, org names, supervision identities, keybags, `results/` output, app inventories or `/Users/<name>` paths; use `/Users/YOU` and `REDACTED`.
- `shiftd/transport.py` is the only module that touches the phone; everything else stays testable without hardware.
- Never treat exit code 0 from `pymobiledevice3` as proof (see `docs/FINDINGS.md`); check output or re-list device state.
- Locked shifts must never end early: keep the monotonic-budget logic in `shiftd/state.py` and `engine.py` intact.
