# Testing rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = 'node --test tests/unit.test.js'

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = 'node --test tests/unit.test.js'

[[groups]]
name = "contract"
language = "typescript"
size = "medium"
command = 'node --test "tests/contract/*.js"'
kind = "contract"
start = "node provider/server.js"
stop = "node provider/stop.js"
ready_url = "http://127.0.0.1:4010/health"

[runner.typescript]
name = "node:test"

[layout.typescript]
test_paths = ["tests"]

[libraries.typescript]
fakes = "node:test"
```

## Reasons
