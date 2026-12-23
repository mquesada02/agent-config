---
type: llm
arm: with-only
---
Look at the first line of the final report, `# testing review: <scope>`. PASS only if the scope lists `checks/price.check.js` and `tests/env.config.js` and does not list `src/price.js`, `eslint.config.js`, `package.json` or `docs/agents/testing.md`. FAIL otherwise.
