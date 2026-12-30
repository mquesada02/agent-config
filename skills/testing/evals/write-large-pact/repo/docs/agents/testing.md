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
name = "contract"
language = "typescript"
size = "medium"
command = 'node --test "tests/contract/**/*.contract.ts"'
kind = "contract"

[runner.typescript]
name = "node:test"

[layout.typescript]

[libraries.typescript]
fakes = []
```
