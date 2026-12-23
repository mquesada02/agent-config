# Test rules

```toml
[[languages]]
name = "typescript"
root = "."

[commands.typescript]
test = "npx vitest run"
worker_flag = "--maxWorkers"
changed = "--changed"

[[groups]]
name = "unit"
language = "typescript"
size = "small"
command = "npx vitest run"

[[groups]]
name = "e2e"
language = "typescript"
size = "large"
command = "npx playwright test"

[runner.typescript]
name = "vitest"
package_manager = "npm"
module_format = "esm"

[layout.typescript]
test_paths = ["tests"]
file_pattern = ["**/*.{test,spec}.?(c|m)[jt]s?(x)"]

[libraries.typescript]
fakes = []
```
