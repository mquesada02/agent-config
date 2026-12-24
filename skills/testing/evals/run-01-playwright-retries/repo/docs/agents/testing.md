# Testing rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = 'node --test tests/unit.test.js'

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test tests/unit.test.js'

[[groups]]
name = "e2e"
language = "typescript"
size = "large"
command = 'npx playwright test'
kind = "e2e-browser"

[runner.typescript]
name = "node:test"

[layout.typescript]
test_paths = ["tests"]

[libraries.typescript]
fakes = "node:test"
```

## Reasons
