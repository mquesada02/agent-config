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

[[groups]]
name = "tax"
language = "typescript"
size = "small"
command = "node --test src/tax.test.js"

[runner.typescript]
name = "node:test"

[layout.typescript]
test_path_pattern = "tests/<subdir>/<stem>.test.<ext>"

[libraries.typescript]
fakes = "node:test"
```
