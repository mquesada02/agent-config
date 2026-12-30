# Testing rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = 'node --test'

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test'
kind = "unit"

[[groups]]
name = "end to end"
language = "typescript"
size = "large"
command = 'npx playwright test'

[runner.typescript]
name = "node:test"

[layout.typescript]
kind_path_patterns = { e2e-browser = "e2e/<stem>.e2e.ts" }

[libraries.typescript]
fakes = []
```
