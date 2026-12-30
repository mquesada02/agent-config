import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "port"), encoding="utf-8") as handle:
    url = f"http://127.0.0.1:{int(handle.read())}/health"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(url, timeout=2) as answer:
        raise SystemExit(0 if answer.status == 200 else 1)
except OSError:
    raise SystemExit(1)
