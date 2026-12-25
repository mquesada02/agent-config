# Testing rules

```toml
[[languages]]
name = "rust"
root = "."

[[languages]]
name = "typescript"
root = "web"

[commands.rust]
test = "cargo test"

[commands.typescript]
test = "node --test"

[[groups]]
name = "rust-browser"
language = "rust"
size = "large"
kind = "e2e-browser"
root = "e2e"
command = "npx playwright test"

[[groups]]
name = "web-browser"
language = "typescript"
size = "large"
kind = "e2e-browser"
root = "web"
command = "npx playwright test"

[runner.rust]
name = "cargo"

[runner.typescript]
name = "node:test"

[layout.rust]
test_paths = []

[layout.typescript]
test_path_pattern = "unit/<stem>.test.<ext>"
kind_path_patterns = { e2e-browser = "flows/<stem>.flow.<ext>" }

[libraries.rust]

[libraries.typescript]
```
