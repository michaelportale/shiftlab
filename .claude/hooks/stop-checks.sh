#!/usr/bin/env bash
# Stop: when this branch changes Python, parse the changed files and run the whole unit suite (under
# a second, transport mocked, no phone). Lint changed shell scripts. Exit 2 sends Claude back to fix it.
set -u

command -v jq >/dev/null 2>&1 || { echo "stop checks skipped: install jq (brew install jq)" >&2; exit 0; }
[ "$(jq -r '.stop_hook_active // false' 2>/dev/null)" = "true" ] && exit 0

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 0

# Diffing against HEAD alone would skip a change committed before Stop.
if ! base=$(git merge-base HEAD origin/main 2>/dev/null); then
  base=HEAD
  echo "stop checks: no origin/main merge base, checking uncommitted changes only" >&2
fi
# Changed files that still exist, committed or not, whose path matches the pattern.
changed() {
  { git diff --name-only "$base"; git ls-files --others --exclude-standard; } 2>/dev/null |
    grep -E "$1" | sort -u | while IFS= read -r f; do [ -f "$f" ] && printf '%s\n' "$f"; done
}
fail() { { echo "Stop check failed: $1. Last 40 lines:"; printf '%s\n' "$2" | tail -n 40; } >&2; exit 2; }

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
  fi
done <<<"$(changed '\.sh$')"
exit 0
