# Test rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = "pytest -q"
worker_flag = "-n"

[[groups]]
name = "unit"
language = "python"
size = "small"
command = "pytest tests/unit"

[[groups]]
name = "contract"
language = "python"
size = "medium"
command = "pytest tests/contract"

[runner.python]
name = "pytest"
testpaths = ["tests"]
pythonpath = ["."]

[layout.python]
test_paths = ["tests"]
file_pattern = ["test_*.py", "*_test.py"]
setup_files = []

[libraries.python]
fakes = []
```

## Conventions

- Keep tests small.
