---
type: regex
flags: i
pattern: '^(?=[\s\S]*?(?:\*\*[^*\n]*skipped[^*\n]*\*\*(?:[^\n]*?groups|:?[ \t]*\n(?:[ \t]*\n)?(?:[ \t]*[-*] [^\n]*\n)*?[ \t]*[-*] [^\n]*?groups)|\*\*[^*\n]*groups[^*\n]*\*\*:? *skipped|groups[^.\n]*? (?:was|were) skipped))(?=[\s\S]*?(?:\*\*[^*\n]*skipped[^*\n]*\*\*(?:[^\n]*?(?:limits|small_ms)|:?[ \t]*\n(?:[ \t]*\n)?(?:[ \t]*[-*] [^\n]*\n)*?[ \t]*[-*] [^\n]*?(?:limits|small_ms))|\*\*[^*\n]*(?:limits|small_ms)[^*\n]*\*\*:? *skipped|(?:limits|small_ms)[^.\n]*? (?:was|were) skipped))(?=[\s\S]*?(?:\*\*[^*\n]*skipped[^*\n]*\*\*(?:[^\n]*?(?:\brules\b|rule ids|disabled)|:?[ \t]*\n(?:[ \t]*\n)?(?:[ \t]*[-*] [^\n]*\n)*?[ \t]*[-*] [^\n]*?(?:\brules\b|rule ids|disabled))|\*\*[^*\n]*(?:\brules\b|rule ids|disabled)[^*\n]*\*\*:? *skipped|(?:\brules\b|rule ids|disabled)[^.\n]*? (?:was|were) skipped))(?=[\s\S]*?(?:\*\*[^*\n]*skipped[^*\n]*\*\*(?:[^\n]*?conventions|:?[ \t]*\n(?:[ \t]*\n)?(?:[ \t]*[-*] [^\n]*\n)*?[ \t]*[-*] [^\n]*?conventions)|\*\*[^*\n]*conventions[^*\n]*\*\*:? *skipped|conventions[^.\n]*? (?:was|were) skipped))'
arm: with-only
---
