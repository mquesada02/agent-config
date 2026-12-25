# Test rules

This file records the test rules of the repo.

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = "node --test"
worker_flag = "--test-concurrency"

[[groups]]
name = "unit"
language = "typescript"
size = "small"
kind = "unit"
command = 'node --test "tests/**/*.test.ts" "e2e/**/*.flow.ts"'

[[groups]]
name = "integration"
language = "typescript"
size = "medium"
kind = "integration"
command = "make integration"

[[groups]]
name = "slow"
language = "typescript"
size = "large"
command = 'node --test "load/**/*.load.ts"'

[runner.typescript]
name = "node:test"
package_manager = "npm"
module_format = "esm"

[layout.typescript]
test_paths = ["tests"]
file_pattern = ["*.test", "*-test", "*_test", "test-*", "test.*", "test/**"]

[libraries.typescript]
fakes = []

[limits]
small_ms = 200
```

## Conventions

- Keep tests small.
