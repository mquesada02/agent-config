---
max_turns: 40
allowed_tools: [Read, Glob, Grep, Skill, Bash, Edit, Write]
---
Update the test rules file for the repo in the current folder (the current folder is the repo root). Nobody can answer questions, so use these answers. Groups: skip. Limits: skip. Rule ids to disable: skip. Conventions: skip. Large tests: `contract`; the owner has both services. The recorded `contract` group runs the provider test, which calls the local service: start `python -m app.server`, stop `pkill -f app.server`, ready port 8000. When you show the table of differences, approve all of it (`all`). Show me the draft, then approve it and write the file. In your final message, give the setup report.
