"""A real, local Server-Sent Events server for the observation stream.

Framed as the production core sends it (read from a live host): content-type
text/event-stream; each connection carries snapshots one every few seconds,
each as `event: snapshot`, `id: <revision>`, `data: {…}` and a blank line; no
`retry:` field; the server closes the connection after its lifetime (25 s).
`lifetime`, `interval` and an optional `retry` (milliseconds) make a
time-compressed variant for rotation tests.

Playwright's route.fulfill delivers a body all at once, so the stream path is
rewritten (route.continue_) to this server over HTTPS with a throwaway
self-signed certificate; the browser still sees its own origin, so the CSP's
connect-src 'self' holds. Contacts nothing beyond 127.0.0.1.
"""

import json
import ssl
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class StreamServer:
    def __init__(self, snapshot, lifetime=25.0, interval=3.0, retry=None):
        """`snapshot()` returns the overview to send (a dict)."""
        self.snapshot = snapshot
        self.lifetime = lifetime
        self.interval = interval
        self.retry = retry
        self.refuse = None  # an HTTP status to answer with instead of a stream
        self.connections = []  # one dict per connection: started, last_event_id, events
        self.revision = 100
        self._stop = threading.Event()
        self._dir = tempfile.TemporaryDirectory()
        cert, key = Path(self._dir.name) / "cert.pem", Path(self._dir.name) / "key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
             "-keyout", str(key), "-out", str(cert)],
            check=True, capture_output=True,
        )
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if not self.path.startswith("/api/v1/observations/stream"):
                    self.send_error(404)
                    return
                record = {"started": time.monotonic(), "last_event_id": self.headers.get("Last-Event-ID"), "events": 0}
                server.connections.append(record)
                if server.refuse:
                    body = json.dumps({"code": "unavailable", "message": "Stream refused by the fixture", "retry": True, "audit_id": "fixture-stream"}).encode()
                    self.send_response(server.refuse)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                end = time.monotonic() + server.lifetime
                try:
                    if server.retry is not None:
                        self.wfile.write(f"retry: {server.retry}\n\n".encode())
                    while time.monotonic() < end and not server._stop.is_set():
                        server.revision += 1
                        data = json.dumps(server.snapshot(), separators=(",", ":"))
                        self.wfile.write(f"event: snapshot\nid: {server.revision}\ndata: {data}\n\n".encode())
                        self.wfile.flush()
                        record["events"] += 1
                        server._stop.wait(min(server.interval, max(0.0, end - time.monotonic())))
                except (BrokenPipeError, ConnectionResetError):
                    pass
                # The server ends the connection, as the core does after its lifetime.
                self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        self.httpd.socket = context.wrap_socket(self.httpd.socket, server_side=True)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"https://127.0.0.1:{self.port}/api/v1/observations/stream"

    def route(self, route):
        """Hand a page's stream request to this server (same origin as far as the page knows)."""
        route.continue_(url=self.url)

    def close(self):
        self._stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self._dir.cleanup()
