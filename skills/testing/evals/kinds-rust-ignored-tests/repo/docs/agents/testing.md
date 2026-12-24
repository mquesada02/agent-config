# Test rules

```toml
[[languages]]
name = "rust"
root = "."

[commands.rust]
test = "cargo nextest run"
worker_flag = "-- --test-threads"
doc = "cargo test --doc"

[[groups]]
name = "unit"
language = "rust"
size = "small"
command = "cargo nextest run"

[[groups]]
name = "ignored"
language = "rust"
size = "large"
command = "cargo test --doc -- --ignored"

[runner.rust]
name = "nextest"
profiles = []
test_groups = []
retries = {}
timeouts = {}
features = []

[layout.rust]
test_paths = ["tests"]
file_pattern = ["tests/*.rs", "#[cfg(test)] modules"]
setup_files = []
members = ["demo"]

[libraries.rust]
fakes = "hand-written"
```
