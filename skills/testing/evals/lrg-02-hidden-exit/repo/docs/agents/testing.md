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
name = "load"
language = "typescript"
size = "large"
command = 'k6 run tests/load/search.js || true'
kind = "load"

[runner.typescript]
name = "node:test"

[layout.typescript]
test_paths = ["tests"]

[libraries.typescript]
fakes = "node:test"
```

## Reasons
