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
command = "node --test"
kind = "smoke"

[runner.typescript]
name = "node:test"

[layout.typescript]
test_paths = ["src", "checks", "tests"]
test_path_pattern = "checks/<stem>.check.<ext>"

[libraries.typescript]
fakes = "node:test"
```
