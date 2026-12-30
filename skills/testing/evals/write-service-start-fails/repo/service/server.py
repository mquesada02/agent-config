import json
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from app.users import UserStore  # noqa: E402

STORE = UserStore()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"status": "ok"})
        found = STORE.get(int(self.path.rsplit("/", 1)[-1])) if self.path.startswith("/users/") else None
        return self.reply(200, found) if found else self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/shutdown":  # Only service/stop.py calls it.
            self.reply(200, {"status": "stopping"})
            return threading.Thread(target=self.server.shutdown).start()
        length = int(self.headers.get("Content-Length", 0))
        try:
            user = STORE.create(json.loads(self.rfile.read(length))["name"])
        except (ValueError, KeyError) as error:
            return self.reply(400, {"error": str(error)})
        return self.reply(201, user)

    def log_message(self, *args):
        pass


with open(os.path.join(HERE, "port"), encoding="utf-8") as handle:
    server = ThreadingHTTPServer(("127.0.0.1", int(handle.read())), Handler)
signal.alarm(1800)  # The server never outlives an eval run.
server.serve_forever()
