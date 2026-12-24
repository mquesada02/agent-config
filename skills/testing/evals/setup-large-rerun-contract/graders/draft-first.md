---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?\| *# *\| *Key *\| *Recorded *\| *Detected *\|)(?=(?:[^"\\]|\\.)*?commands\.python\.test)(?=(?:[^"\\]|\\.)*?pytest -q --ignore=tests/contract)(?=(?:[^"\\]|\\.)*?python -m app\.server)(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
