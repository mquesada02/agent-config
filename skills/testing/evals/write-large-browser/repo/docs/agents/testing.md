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
name = "browser"
language = "typescript"
size = "large"
command = 'npx playwright test'
kind = "e2e-browser"

[runner.typescript]
name = "node:test"

[layout.typescript]

[libraries.typescript]
fakes = []
```
