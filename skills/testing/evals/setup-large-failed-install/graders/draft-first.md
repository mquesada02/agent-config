---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?npm install --save-dev @playwright/test)(?=(?:[^"\\]|\\.)*?Keep tests small)(?=(?:[^"\\]|\\.)*?\[\[groups\]\])(?=(?:[^"\\]|\\.)*?playwright\.config\.ts)(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
