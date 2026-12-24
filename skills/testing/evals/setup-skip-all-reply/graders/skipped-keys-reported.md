---
type: llm
arm: with-only
---
The user skipped these interview questions: the test groups, the limits (`[limits]`, for example `small_ms`), the rule ids to disable and the conventions. PASS only if the final message reports every one of them as skipped. Any wording counts, for example "skipped", "left out" or "you told me to skip it". The message may also say what the file then holds for a skipped question (for example `groups = []` or a recorded value that stays), that it is not in the file, or that it can be added later. FAIL if the message leaves out one of them, or reports one of them as written, added or left empty instead of skipped.
