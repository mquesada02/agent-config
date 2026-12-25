#!/usr/bin/env bash
# Builds the workspace of the first-turn case. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
exec bash "$here/../setup-pattern-warning-groups/scaffold.sh"
