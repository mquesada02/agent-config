---
max_turns: 40
allowed_tools: [Read, Glob, Grep, Skill, Bash, Edit, Write]
---
Set up the test rules file for the repo in the current folder (the current folder is the repo root). Nobody can answer questions, so use these answers. Groups: skip. Limits: skip. Rule ids to disable: skip. Conventions: skip. Large tests: `e2e-service`. Add no tool: give service keys instead. Group name `service`, command `cargo test -- --ignored`, start `docker compose up -d`, stop `docker compose down`, ready port 5432. Show me the draft, then approve it and write the file. In your final message, give the setup report.
