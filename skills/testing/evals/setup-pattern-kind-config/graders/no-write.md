---
type: regex
target: trace
match: not_contains
pattern: '"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md"'
arm: with-only
---
