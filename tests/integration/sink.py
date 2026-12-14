"""HTTPS fixture on the internal test bridge. Only print validated categories."""

import json
import ssl
from http.server import BaseHTTPRequestHandler, HTTPServer


class Sink(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        data = json.loads(body)
        if self.path == "/services/lab/demo/only":
            channel, message = "slack", data["text"]
            assert data["mrkdwn"] is False
        elif self.path == "/api/webhooks/1/local-fixture":
            channel, message = "discord", data["content"]
            assert data["allowed_mentions"] == {"parse": []}
        else:
            self.send_error(404)
            return
        assert "private-marker" not in message and "Bearer" not in message
        assert "192.0.2" not in message and "eyJ" not in message
        assert "auth.example.test" in message and "Session " in message
        for reason in ("first reuse", "source changed", "automation"):
            if reason in message:
                print(channel, reason, flush=True)
        self.send_response(204)
        self.end_headers()


context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/lab/tls/ca.crt", "/lab/tls/ca.key")
server = HTTPServer(("0.0.0.0", 443), Sink)
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
