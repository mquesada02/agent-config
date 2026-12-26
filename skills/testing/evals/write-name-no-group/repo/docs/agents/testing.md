# Testing rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = "node --test"

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test "src/**/*.test.js"'

[runner.typescript]
name = "node:test"

[layout.typescript]
test_paths = []
test_path_pattern = "checks/<stem>.test.<ext>"

[libraries.typescript]
fakes = "node:test"
```
