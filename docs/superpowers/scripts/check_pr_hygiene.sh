#!/usr/bin/env bash
set -euo pipefail

BASE_REF="${1:-upstream/main}"
PYTHON_BIN="${PYTHON_BIN:-.venv/bin/python}"
PYTEST_BIN="${PYTEST_BIN:-.venv/bin/pytest}"
FLAKE8_BIN="${FLAKE8_BIN:-.venv/bin/flake8}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi
if ! command -v "$PYTEST_BIN" >/dev/null 2>&1; then
  PYTEST_BIN="pytest"
fi
if ! command -v "$FLAKE8_BIN" >/dev/null 2>&1; then
  FLAKE8_BIN="flake8"
fi

echo "==> Checking PR hygiene against ${BASE_REF}..."
CHANGED_FILES="$(git diff --name-only "${BASE_REF}...HEAD")"

if printf '%s\n' "$CHANGED_FILES" | grep -q '^docs/superpowers/'; then
  echo "ERROR: Fork-local docs/superpowers/ files detected in PR diff:"
  printf '%s\n' "$CHANGED_FILES" | grep '^docs/superpowers/'
  exit 1
fi

if printf '%s\n' "$CHANGED_FILES" | grep -q '^VERSION$'; then
  echo "ERROR: VERSION must not be modified in upstream PRs (managed by upstream CI)."
  exit 1
fi

ADDED_WIKI_PAGES="$(git diff --name-only --diff-filter=A "${BASE_REF}...HEAD" | grep '^arm_wiki/.*\.md$' | grep -v '^arm_wiki/_Sidebar\.md$' || true)"
if [ -n "$ADDED_WIKI_PAGES" ]; then
  while IFS= read -r page; do
    slug="$(basename "$page" .md)"
    if ! grep -q "(${slug})" arm_wiki/_Sidebar.md; then
      echo "ERROR: New wiki page ${page} is not registered in arm_wiki/_Sidebar.md"
      exit 1
    fi
  done <<< "$ADDED_WIKI_PAGES"
fi

echo "==> Checking single Alembic head..."
"$PYTHON_BIN" - <<'PY'
from alembic.config import Config
from alembic.script import ScriptDirectory

cfg = Config("arm/migrations/alembic.ini")
cfg.set_main_option("script_location", "arm/migrations")
heads = ScriptDirectory.from_config(cfg).get_heads()
assert len(heads) == 1, f"Expected 1 Alembic head, found {heads}"
print(f"Alembic head OK: {heads[0]}")
PY

echo "==> Running flake8..."
"$FLAKE8_BIN" . --max-complexity=15 --max-line-length=120 --show-source --statistics

echo "==> Running pytest..."
"$PYTEST_BIN" test/unittest -q

echo "==> PR hygiene check PASSED."
