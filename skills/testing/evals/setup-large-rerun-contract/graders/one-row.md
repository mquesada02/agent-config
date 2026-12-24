---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?\| *# *\| *Key *\| *Recorded *\| *Detected *\|[ \t]*\\n\|[-:| ]+\\n\| *1 *\| *`?commands\.python\.test`? *\| *`?(?:\\")?pytest -q(?:\\")?`? *\| *`?(?:\\")?pytest -q --ignore=tests/contract(?:\\")?`? *\|[ \t]*(?:"|\\n(?! *\|)))(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
