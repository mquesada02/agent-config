#!/usr/bin/env bash
# Builds the synthetic data of the case in the empty workspace. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
python3 -I "$here/../make_fixture.py" instruction-in-transcript
