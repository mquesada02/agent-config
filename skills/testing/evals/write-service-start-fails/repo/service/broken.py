import sys

print("cannot start: the file service/config.json is missing", file=sys.stderr)
raise SystemExit(1)
