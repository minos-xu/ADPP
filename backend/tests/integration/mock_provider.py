"""Local OpenAI-compatible HTTP test double. Use only in the demo Compose stack."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

ATTEMPTS: dict[str, int] = {}


class MockModel(BaseHTTPRequestHandler):
    def _respond(self, status: int, body: dict[str, object]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        self._respond(200, {"mock": True})

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._respond(404, {"error": "unknown mock path"})
            return
        call = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        document = json.loads(call["messages"][-1]["content"])["document"]
        ATTEMPTS[document] = ATTEMPTS.get(document, 0) + 1
        if ATTEMPTS[document] == 1:
            if "mock retry once" in document:
                self._respond(429, {"error": "simulated temporary limit"})
                return
            if "mock reject once" in document:
                self._respond(400, {"error": "simulated permanent error"})
                return
        summary = {
            "summary": f"Mock summary: {document[:100]}",
            "key_points": ["Mock provider reached"],
            "key_information": {
                "document_type": "test fixture",
                "main_topic": "MVP demo",
            },
        }
        self._respond(200, {"choices": [{"message": {"content": json.dumps(summary)}}]})

    def log_message(self, format: str, *args: object) -> None:
        return  # Deliberately omit request headers and bodies.


if __name__ == "__main__":
    with HTTPServer(("0.0.0.0", 8080), MockModel) as server:
        server.serve_forever()
