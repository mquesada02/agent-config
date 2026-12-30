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
name = "load"
language = "typescript"
size = "large"
command = 'k6 run -e BASE_URL=http://127.0.0.1:8080'
kind = "load"

[runner.typescript]
name = "node:test"

[layout.typescript]

[libraries.typescript]
fakes = []
```
