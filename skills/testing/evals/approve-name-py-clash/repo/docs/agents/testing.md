# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = "python -m pytest"

[[groups]]
name = "unit"
language = "python"
size = "small"
command = "python -m pytest"

[runner.python]
name = "pytest"

[layout.python]
test_paths = ["tests"]
test_path_pattern = "tests/<subdir>/test_<stem>.py"
```
