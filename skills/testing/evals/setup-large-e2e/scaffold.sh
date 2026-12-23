#!/usr/bin/env bash
# Copies the fixture repo into the empty workspace and makes it a git repo. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
cp -r "$here/repo/." .
git init -q
python3 -I "$here/seed_npm_cache.py" "$PWD"
git add -A
git -c user.name=x -c user.email=x@example.invalid commit -q -m fixture
