#!/usr/bin/env bash
# Copies the fixture repo into the empty workspace. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
cp -r "$here/repo/." .
git init -q -b main
git add -A
git reset -q -- src/price.test.js src/tax.test.js src/tax.test.js.snapshot src/stock.test.js src/all.test.js
git -c user.name=x -c user.email=x@example.invalid commit -q -m fixture
git add src/tax.test.js src/tax.test.js.snapshot src/stock.test.js src/all.test.js
