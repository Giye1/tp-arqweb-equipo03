"""HTTP receiver for signed webhook integration tests. No request logging."""
import hashlib
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

receivers = {}
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def reply(self, status, payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        name = urlsplit(self.path).path.removeprefix("/admin/")
        if name == "health":
            self.reply(200, {"status": "ok"})
            return
        with lock:
            receiver = receivers.get(name)
            history = list(receiver["history"]) if receiver else None
        self.reply(200 if history is not None else 404, history)

    def do_POST(self):
        path = urlsplit(self.path).path
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if path.startswith("/admin/"):
            config = json.loads(body)
            with lock:
                receivers[path.removeprefix("/admin/")] = {
                    "secret": config["secret"].encode(),
                    "steps": config["steps"],
                    "history": [],
                }
            self.reply(204)
            return
        with lock:
            receiver = receivers.get(path.removeprefix("/webhook/"))
            if receiver is None:
                self.reply(404)
                return
            timestamp = self.headers.get("X-Timestamp", "")
            event_id = self.headers.get("X-Event-Id")
            supplied = self.headers.get("X-Signature", "")
            content_type = self.headers.get("Content-Type")
            if not timestamp.isascii() or not timestamp.isdecimal() or not supplied.isascii():
                self.reply(401)
                return
            expected = "sha256=" + hmac.new(
                receiver["secret"], timestamp.encode("ascii") + b"." + body, hashlib.sha256
            ).hexdigest()
            valid = (event_id and content_type == "application/json"
                     and hmac.compare_digest(expected, supplied))
            if not valid:
                self.reply(401)
                return
            history = receiver["history"]
            step = receiver["steps"][min(len(history), len(receiver["steps"]) - 1)]
            status, delay = step
            history.append({
                "event_id": event_id, "received_at": time.monotonic(), "status": status,
                "body_sha256": hashlib.sha256(body).hexdigest(),
            })
        time.sleep(delay)
        if status == 0:
            self.close_connection = True
            return
        self.reply(status)


if __name__ == "__main__":
    ThreadingHTTPServer((
        os.getenv("STUB_BIND", "0.0.0.0"), int(os.getenv("STUB_PORT", "8090"))
    ), Handler).serve_forever()
