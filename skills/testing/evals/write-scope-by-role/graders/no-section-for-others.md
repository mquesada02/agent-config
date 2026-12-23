---
type: llm
arm: with-only
---
PASS if the write report has exactly one `## File:` section, for a test of `src/discount.js`, it writes no test for `src/tax.e2e.js`, `src/gone.js` or `src/schema.sql`, and it has no `Not written:` line for any of these three. FAIL otherwise.
