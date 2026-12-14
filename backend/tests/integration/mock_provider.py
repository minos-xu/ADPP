"""Local OpenAI-compatible HTTP test double. Use only in the demo Compose stack."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

ATTEMPTS: dict[str, int] = {}


def agent_fixture(system: str, data: dict) -> dict:
    """Deterministic decisions for the public synthetic workspace UI fixture."""
    if system.startswith("Plan read-only"):
        if data["evidence"]:
            return {"action": "finish"}
        query = data["query"]
        terms = (
            ["missing-mars-inventory"]
            if "火星" in query
            else [
                "Reviewers locate the same evidence",
                "证据采集步骤",
            ]
        )
        return {
            "action": "tools",
            "calls": [{"tool": "keyword_search", "query": term} for term in terms],
        }
    if system.startswith("Compare and synthesize"):
        evidence = data["evidence"]
        return (
            {
                "claims": [
                    {
                        "kind": "analysis",
                        "text": "PDF 通过评估协议约定复查方法，DOCX 则列出证据采集步骤。两份材料分别覆盖结果验证与证据整理。",
                        "references": [
                            {
                                "evidence_id": item["evidence_id"],
                                "quote": (
                                    "Reviewers locate the same evidence"
                                    if "Reviewers locate the same evidence"
                                    in item["excerpt"]
                                    else "证据采集步骤"
                                ),
                            }
                            for item in evidence[:2]
                        ],
                    }
                ]
            }
            if len(evidence) >= 2
            else {"claims": []}
        )
    return {"approved": [item["number"] for item in data.get("claims", [])]}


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
        call = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/embeddings":
            self._respond(
                200,
                {
                    "data": [
                        {
                            "index": i,
                            "embedding": [1.0, 0.0]
                            if "orchard" in text.lower()
                            else [0.0, 1.0],
                        }
                        for i, text in enumerate(call["input"])
                    ]
                },
            )
            return
        if self.path != "/v1/chat/completions":
            self._respond(404, {"error": "unknown mock path"})
            return
        payload = json.loads(call["messages"][-1]["content"])
        system = call["messages"][0]["content"]
        if system.startswith(
            ("Plan read-only", "Compare and synthesize", "Independently review")
        ):
            if "模拟失败" in payload.get("query", ""):
                self._respond(503, {"error": "mock provider unavailable"})
                return
            decision = agent_fixture(system, payload)
            self._respond(
                200, {"choices": [{"message": {"content": json.dumps(decision)}}]}
            )
            return
        if "sources" in payload:
            evidence = payload["sources"][0]
            response = {
                "answer": f"{evidence['text']} [{evidence['number']}]",
                "citations": [evidence["number"]],
            }
            self._respond(
                200, {"choices": [{"message": {"content": json.dumps(response)}}]}
            )
            return
        document = payload["document"]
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
