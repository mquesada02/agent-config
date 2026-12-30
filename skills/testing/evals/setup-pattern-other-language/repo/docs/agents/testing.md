# Test rules

This file records the test rules of the repo.

```toml
[[languages]]
name = "typescript"
root = "."

[[languages]]
name = "python"
root = "."

[commands.typescript]
test = "node --test"
worker_flag = "--test-concurrency"

[commands.python]
test = "pytest"

[[groups]]
name = "unit"
language = "typescript"
size = "small"
kind = "unit"
command = 'node --test "e2e/**/*.flow.ts"'

[[groups]]
name = "everything"
language = "python"
size = "medium"
command = "make check"

[runner.typescript]
name = "node:test"
package_manager = "npm"
module_format = "esm"

[runner.python]
name = "pytest"

[layout.typescript]
test_paths = ["tests"]
kind_path_patterns = { e2e-browser = "e2e/<stem>.flow.<ext>" }

[layout.python]
test_paths = ["tests"]

[libraries.typescript]
fakes = []

[libraries.python]
fakes = []
```
