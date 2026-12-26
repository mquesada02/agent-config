# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = "python3 -m pytest"

[[groups]]
name = "unit"
language = "python"
size = "small"
command = "python3 -m pytest"

[runner.python]
name = "pytest"

[layout.python]
test_paths = ["tests"]
test_path_pattern = "checks/test_<stem>.py"

[libraries.python]
```
