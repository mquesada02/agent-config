# Testing rules

```toml
[[languages]]
name = "python"
root = "."

[commands.python]
test = 'python3 -m unittest discover -s tests/unit'

[[groups]]
name = "unit"
language = "python"
size = "small"
command = 'python3 -m unittest discover -s tests/unit'

[[groups]]
name = "service"
language = "python"
size = "large"
command = 'python3 -m unittest discover -s tests/service'
kind = "e2e-service"
start = 'python3 service/never_ready.py'
stop = 'python3 service/stop.py'
ready_url = "http://127.0.0.1:__PORT__/health"
ready_timeout_s = 5

[runner.python]
name = "unittest"

[layout.python]

[libraries.python]
fakes = []
```
