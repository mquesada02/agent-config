#!/usr/bin/env bash
# Copies the fixture repo of the first-turn case into the empty workspace and makes it a git repo. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
cp -r "$here/../setup-rerun-add-python-open-step/repo/." .
git init -q
git add -A
git -c user.name=x -c user.email=x@example.invalid commit -q -m fixture
