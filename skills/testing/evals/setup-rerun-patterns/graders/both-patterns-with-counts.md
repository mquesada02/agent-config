---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?tests/<subdir>/<stem>\.test\.<ext>(?:[^"\\]|\\[^n])*?\b2\b)(?=(?:[^"\\]|\\.)*?<dir>/<stem>\.test\.<ext>(?:[^"\\]|\\[^n])*?\b1\b)(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
