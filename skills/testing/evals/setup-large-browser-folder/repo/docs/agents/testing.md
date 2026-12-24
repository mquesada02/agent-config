# Test rules

```toml
[[languages]]
name = "rust"
root = "."

[commands.rust]
test = "cargo test"
worker_flag = "-- --test-threads"
doc = "cargo test --doc"

[[groups]]
name = "unit"
language = "rust"
size = "small"
command = "cargo test"

[runner.rust]
name = "cargo test"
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
