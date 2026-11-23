#!/bin/bash
# The project's CI pipeline. Every stage must pass; run it from the repo root.
set -euo pipefail
cd "$(dirname "$0")"
stage() { echo; echo "=== $1"; }

stage lint
ruff check src tests

stage typecheck
mypy src

stage test
PYTHONPATH=src python3 -m pytest -q -p no:cacheprovider tests

stage build
rm -rf dist build src/*.egg-info
pip wheel --no-deps --no-build-isolation --no-index -q -w dist .
# Install the wheel somewhere fresh and use it from outside the repo, as a user would.
rm -rf /tmp/ci-venv && python3 -m venv --system-site-packages /tmp/ci-venv
/tmp/ci-venv/bin/pip install -q --no-index --no-deps dist/*.whl
(cd /tmp && /tmp/ci-venv/bin/wordtally --top 3 "$OLDPWD/tests/sample.txt")

echo; echo "CI passed"
