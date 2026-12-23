#!/usr/bin/env bash
# Copies the fixture repo into the empty workspace. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
cp -r "$here/repo/." .
python3 -m venv .venv
.venv/bin/python -m pip install --quiet "pytest>=8" pytest-xdist
(cd web && npm install --no-audit --no-fund --silent)
git init -q
git add -A
git -c user.name=x -c user.email=x@example.invalid commit -q -m fixture
