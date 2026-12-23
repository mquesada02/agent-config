---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?\[\[groups\]\])(?=(?:[^"\\]|\\.)*?\[commands)(?=(?:[^"\\]|\\.)*?\[runner)(?=(?:[^"\\]|\\.)*?\[layout)(?=(?:[^"\\]|\\.)*?\[libraries)(?=(?:[^"\\]|\\.)*?RUN-05)(?=(?:[^"\\]|\\.)*?Keep tests small)(?=(?:[^"\\]|\\.)*?# Test rules)(?=(?:[^"\\]|\\.)*?\[\[languages\]\])(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
