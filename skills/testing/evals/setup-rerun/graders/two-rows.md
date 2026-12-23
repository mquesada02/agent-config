---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?\| *# *\| *Key *\| *Recorded *\| *Detected *\|[ \t]*\\n\|[-:| ]+\\n\| *1 *\| *`?commands\.typescript\.test`? *\|(?:[^"\\]|\\[^n])*\\n\| *2 *\| *`?runner\.typescript\.package_manager`? *\|(?:[^"\\]|\\[^n])*(?:"|\\n(?! *\|)))(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
