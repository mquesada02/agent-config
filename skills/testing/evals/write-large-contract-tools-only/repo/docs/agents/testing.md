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
name = "fuzz"
language = "python"
size = "medium"
command = 'schemathesis run openapi.yaml --url http://127.0.0.1:8000'
kind = "contract"

[[groups]]
name = "breaking"
language = "python"
size = "medium"
command = 'oasdiff breaking --fail-on ERR origin/main:openapi.yaml openapi.yaml'
kind = "contract"

[runner.python]
name = "pytest"

[layout.python]

[libraries.python]
fakes = []
```
