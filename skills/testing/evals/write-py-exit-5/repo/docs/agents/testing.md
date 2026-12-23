# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = ".venv/bin/python -m pytest"
worker_flag = "-n"

[[groups]]
name = "unit"
language = "python"
size = "small"
command = ".venv/bin/python -m pytest"

[runner.python]
name = "pytest"

[layout.python]
test_paths = ["tests"]

[libraries.python]
fakes = []
```

## Reasons
