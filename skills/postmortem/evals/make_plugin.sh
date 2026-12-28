#!/usr/bin/env bash
# make_plugin.sh <new folder>: builds in <new folder> the plugin that `claude plugin eval` runs. The eval sandbox reads only the plugin
# folder and the workspace, and the script of the skill imports modules of hooks/, so the plugin holds copies of the skill, the hooks
# and the cases, at the same relative places as in the repo.
set -eu
repo="$(cd "$(dirname "$0")/../../.." && pwd)"
mkdir "$1"
mkdir "$1/.claude-plugin" "$1/skills" "$1/skills/postmortem"
printf '{"name": "postmortem", "version": "0.0.0"}\n' > "$1/.claude-plugin/plugin.json"
# Not the cases and the unit tests: a second evals/ folder inside the plugin would run each case twice.
cp -r "$repo"/skills/postmortem/*.md "$repo/skills/postmortem/scripts" "$1/skills/postmortem/"
cp -r "$repo/hooks" "$1/hooks"
cp -r "$repo/skills/postmortem/evals" "$1/evals"
