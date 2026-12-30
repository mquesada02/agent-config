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

[runner.typescript]
name = "node:test"

[layout.typescript]
kind_path_patterns = { property = "tests/property/<stem>.prop.<ext>" }

[libraries.typescript]
fakes = "node:test"
```
