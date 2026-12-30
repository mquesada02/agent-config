import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "port"), encoding="utf-8") as handle:
    url = f"http://127.0.0.1:{int(handle.read())}/shutdown"
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    opener.open(urllib.request.Request(url, method="POST"), timeout=5).close()
except OSError:
    print("no server is listening")
else:
    print("the server is stopped")
