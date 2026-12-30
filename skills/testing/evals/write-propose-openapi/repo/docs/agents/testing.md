# Testing rules

```toml
[[languages]]
name = "typescript"
root = "web"

[[languages]]
name = "python"
root = "svc"

[commands.typescript]
test = 'node --test'

[commands.python]
test = 'pytest'

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test "src/**/*.test.js"'
kind = "unit"

[[groups]]
name = "contract"
language = "python"
size = "medium"
command = 'pytest tests/contract'
kind = "contract"

[runner.typescript]
name = "node:test"

[runner.python]
name = "pytest"

[layout.typescript]

[layout.python]

[libraries.typescript]
fakes = []

[libraries.python]
fakes = []
```
