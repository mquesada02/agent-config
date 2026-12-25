---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?e2e-browser[^a-z]{1,8}e2e/<stem>\.flow\.(?:<ext>|ts))(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
