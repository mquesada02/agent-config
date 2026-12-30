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
name = "service"
language = "python"
size = "large"
command = 'pytest tests/service'
kind = "e2e-service"

[runner.python]
name = "pytest"

[layout.python]

[libraries.python]
fakes = []
```
