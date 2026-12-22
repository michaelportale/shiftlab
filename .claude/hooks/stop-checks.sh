#!/usr/bin/env bash
# Stop: when this branch changes Python, parse the changed files and run the whole unit suite (under
# a second, transport mocked, no phone). Lint changed shell scripts. Exit 2 sends Claude back to fix it.
set -u

command -v jq >/dev/null 2>&1 || { echo '{"systemMessage":"Stop checks skipped: install jq (brew install jq)"}'; exit 0; }
active=$(jq -r '.stop_hook_active // false' 2>/dev/null)

# A failure blocks once per turn. The next stop checks again but only warns, so this cannot loop.
# finish shows the user what still fails or was skipped: stderr stays hidden when a hook exits 0.
warning=""
warn() { echo "$1" >&2; warning="$warning${warning:+; }$1"; }
finish() { [ -z "$warning" ] || jq -cn --arg m "Stop checks: $warning" '{systemMessage: $m}'; exit 0; }
fail() {
  { echo "Stop check failed: $1. Last 40 lines:"; printf '%s\n' "$2" | tail -n 40; } >&2
  [ "$active" = true ] || exit 2
  warn "$1 still failing, and Claude stopped anyway. Any later checks did not run"
  finish
}

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 0

# Diffing against HEAD alone would skip a change committed before Stop.
if ! base=$(git merge-base HEAD origin/main 2>/dev/null); then
  base=HEAD
  warn "no origin/main merge base, checking uncommitted changes only"
fi
# Changed files that still exist, committed or not, whose path matches the pattern.
changed() {
  { git diff --name-only "$base"; git ls-files --others --exclude-standard; } 2>/dev/null |
    grep -E "$1" | sort -u | while IFS= read -r f; do [ -f "$f" ] && printf '%s\n' "$f"; done
}

py=python3; [ -x .venv/bin/python ] && py=.venv/bin/python
export PYTHONDONTWRITEBYTECODE=1
files=$(changed '\.py$')
if [ -n "$files" ]; then
  # Most of shiftlab/ and tools/ has no tests, so parse every changed file as well.
  out=$(printf '%s\n' "$files" | "$py" -c 'import ast, sys
for f in sys.stdin.read().splitlines(): ast.parse(open(f, encoding="utf-8").read(), f)' 2>&1) || fail "Python syntax" "$out"
  out=$("$py" -m unittest discover -s tests 2>&1) || fail "unit tests" "$out"
fi
while IFS= read -r f; do
  [ -n "$f" ] || continue
  out=$(bash -n "$f" 2>&1) || fail "bash -n $f" "$out"
  if command -v shellcheck >/dev/null 2>&1; then
    out=$(shellcheck "$f" 2>&1) || fail "shellcheck $f" "$out"
  else
    warn "shellcheck skipped for $f: brew install shellcheck"
  fi
done <<<"$(changed '\.sh$')"
finish
