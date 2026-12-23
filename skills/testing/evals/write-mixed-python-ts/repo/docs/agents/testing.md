# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[[languages]]
name = "typescript"
root = "web"

[commands.typescript]
test = "npx vitest run"

[commands.python]
test = ".venv/bin/python -m pytest"
worker_flag = "-n"

[[groups]]
name = "unit"
language = "python"
size = "small"
command = ".venv/bin/python -m pytest"

[[groups]]
name = "web-unit"
language = "typescript"
size = "small"
command = "npx vitest run"

[runner.typescript]
name = "vitest"

[runner.python]
name = "pytest"

[layout.python]
test_paths = ["tests"]

[layout.typescript]
test_paths = ["src"]

[libraries.typescript]
fakes = []

[libraries.python]
fakes = []
```

## Reasons
