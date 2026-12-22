
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeEmailProvider:
    """Управляемый HTTP-сервис для тестирования EmailTool."""

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.requests = []
        self.server = None
        self.thread = None

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length)

                fake.requests.append({
                    "path": self.path,
                    "body": body,
                    "headers": dict(self.headers),
                })

                response = (
                    fake.responses.pop(0)
                    if fake.responses
                    else {
                        "status": 202,
                        "content_type": "application/json",
                        "body": {"message_id": "fake-123"},
                        "delay": 0,
                    }
                )

                delay = response.get("delay", 0)
                if delay:
                    time.sleep(delay)

                content_type = response.get(
                    "content_type", "application/json"
                )
                response_body = response.get(
                    "body", {"message_id": "fake-123"}
                )

                if isinstance(response_body, dict):
                    response_body = json.dumps(
                        response_body
                    ).encode("utf-8")
                elif isinstance(response_body, str):
                    response_body = response_body.encode("utf-8")

                self.send_response(response.get("status", 202))
                self.send_header("Content-Type", content_type)
                self.send_header(
                    "Content-Length", str(len(response_body))
                )
                self.end_headers()
                try:
                    self.wfile.write(response_body)
                except OSError:
                    pass

            def log_message(self, format, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.thread.start()
        self.url = (
            f"http://127.0.0.1:{self.server.server_port}"
        )
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

