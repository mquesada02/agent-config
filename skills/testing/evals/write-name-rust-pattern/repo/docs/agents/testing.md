# Testing rules

```toml
[[languages]]
name = "rust"
root = "."

[commands.rust]
test = "cargo nextest run"

[[groups]]
name = "unit"
language = "rust"
size = "small"
command = "cargo nextest run"

[runner.rust]
name = "nextest"

[layout.rust]
test_paths = ["tests"]
test_path_pattern = "<package>/tests/<stem>_test.<ext>"

[libraries.rust]
fakes = "hand-written"
```

## Reasons

