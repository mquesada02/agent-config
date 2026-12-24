---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?k6 run)(?=(?:[^"\\]|\\.)*?AGPL)(?=(?:[^"\\]|\\.)*?npx vitest run)(?=(?:[^"\\]|\\.)*?[Nn]o (?:default tool|tool fits))(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
