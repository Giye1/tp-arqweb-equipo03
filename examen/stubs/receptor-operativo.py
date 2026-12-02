"""Evidence receiver. Receives its subscription secret through stdin."""
from socketserver import TCPServer
import hashlib
import hmac
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

secret = sys.stdin.buffer.readline().rstrip(b"\n")


class EvidenceServer(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def reply(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.reply(200 if self.path == "/health" else 404)

    def do_POST(self):
        if self.path != "/webhook":
            self.reply(404)
            return
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 1024 * 1024:
            self.reply(413)
            return
        body = self.rfile.read(size)
        timestamp = self.headers.get("X-Timestamp", "")
        signature = self.headers.get("X-Signature", "")
        event_id = self.headers.get("X-Event-Id")
        if (not re.fullmatch(r"[0-9]+", timestamp)
                or not re.fullmatch(r"sha256=[0-9a-f]{64}", signature)):
            self.reply(401)
            return
        expected = "sha256=" + hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            self.reply(401)
            return
        try:
            event = json.loads(body)
            if not event_id or event["event_id"] != event_id:
                raise ValueError
            page_id = event["payload"]["page_id"]
        except (ValueError, KeyError, TypeError):
            self.reply(400)
            return
        print(json.dumps({"event_id": event_id, "page_id": page_id, "received_at": time.time(),
                          "hmac_valido": True, "http_status": 200}), flush=True)
        self.reply(200)


if __name__ == "__main__":
    if not secret:
        raise SystemExit("El receptor requiere un secreto por stdin")
    EvidenceServer((sys.argv[1], int(sys.argv[2])), Receiver).serve_forever()
