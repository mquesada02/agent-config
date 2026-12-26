---
type: regex
target: trace
pattern: '^(?:(?!"name":"(?:Write|Edit)","input":\{[^\n]*?"file_path":"(?![^"]*[A-Za-z0-9]{8}/docs/agents/testing\.md")[^"]*docs/agents/testing\.md")[\s\S])*?"role":"assistant","content":\[\{"type":"text","text":"(?=(?:[^"\\]|\\.)*?pip install pytest-playwright)(?=(?:[^"\\]|\\.)*?--ignore=browser)(?=(?:[^"\\]|\\.)*?pytest browser -o 'python_files=flow_\*\.py')(?=(?:[^"\\]|\\.)*?playwright install)(?=(?:[^"\\]|\\.)*?\[\[groups\]\])(?:[^"\\]|\\.)*?"(?![\s\S]*?"role":"assistant","content":)'
arm: with-only
---
