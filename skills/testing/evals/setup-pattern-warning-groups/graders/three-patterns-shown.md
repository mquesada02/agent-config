---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?checks/<stem>\.test\.<ext>)(?=(?:[^"\\]|\\.)*?e2e/<stem>\.flow\.<ext>)(?=(?:[^"\\]|\\.)*?load/<stem>\.load\.<ext>)(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
