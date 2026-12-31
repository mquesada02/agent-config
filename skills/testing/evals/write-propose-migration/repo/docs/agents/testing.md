# Testing rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = 'node --test "src/**/*.test.js"'

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test "src/**/*.test.js"'
kind = "unit"

[[groups]]
name = "service"
language = "typescript"
size = "large"
command = 'node --test tests/service'
kind = "e2e-service"

[runner.typescript]
name = "node:test"

[layout.typescript]

[libraries.typescript]
fakes = []
```
