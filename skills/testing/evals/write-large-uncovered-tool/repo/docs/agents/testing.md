# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = 'pytest'

[[groups]]
name = "unit"
language = "python"
size = "small"
command = 'pytest tests/unit'
kind = "unit"

[[groups]]
name = "load"
language = "python"
size = "large"
command = 'locust -f locustfile.py --headless -t 10s'
kind = "load"

[runner.python]
name = "pytest"

[layout.python]

[libraries.python]
fakes = []
```
