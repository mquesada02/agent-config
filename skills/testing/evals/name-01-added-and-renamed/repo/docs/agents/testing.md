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
test_path_pattern = "tests/<subdir>/<stem>.test.<ext>"
kind_path_patterns = { property = "tests/property/<stem>.prop.test.<ext>" }

[libraries.typescript]
fakes = "node:test"
```
