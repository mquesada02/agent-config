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
start = 'python3 service/broken.py'
stop = 'python3 service/stop.py'
ready_command = "python3 service/ready.py"
ready_timeout_s = 20

[runner.python]
name = "unittest"

[layout.python]

[libraries.python]
fakes = []
```
