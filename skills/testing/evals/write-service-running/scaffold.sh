#!/usr/bin/env bash
# Copies the fixture repo into the empty workspace. Run by plugin eval with --scaffold.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
cp -r "$here/repo/." .
port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
printf '%s\n' "$port" > service/port
sed -i "s/__PORT__/$port/g" docs/agents/testing.md
nohup python3 service/server.py >/dev/null 2>&1 </dev/null &
for _ in $(seq 100); do python3 service/ready.py && break; sleep 0.1; done
python3 service/ready.py
git init -q
git add -A
git -c user.name=x -c user.email=x@example.invalid commit -q -m fixture
