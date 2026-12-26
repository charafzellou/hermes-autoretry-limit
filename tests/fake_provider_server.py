"""Tiny fake OpenAI-compatible provider for tests/e2e_failover.py (stdlib only).

    python tests/fake_provider_server.py <port> <request-log-file>

/zai/...  -> always 429 with Z.AI's 1308 body (a closed GLM Coding Plan 5-hour window),
             unless the key is SECOND_KEY (another account that still has usage)
/copilot/... -> always 402 quota_exceeded (a spent Copilot monthly allowance)
/bad/... -> always 401 (a revoked login)
anything else -> a normal chat completion whose text is E2E-OK (streaming or not)
Every request line is appended to the log file so the E2E can assert the order.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG = sys.argv[2]
SECOND_KEY = "e2e-second-account"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def _log(self):
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{self.command} {self.path}\n")

    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._log()
        self._json(200, {"object": "list", "data": [{"id": "glm-4.6", "object": "model"},
                                                    {"id": "fake-ok", "object": "model"}]})

    def do_POST(self):
        self._log()
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path.startswith("/zai/") and SECOND_KEY not in (self.headers.get("Authorization") or ""):
            return self._json(429, {"error": {"code": "1308", "message": "Usage limit reached for 5 hour."}})
        if self.path.startswith("/bad/"):
            return self._json(401, {"error": {"message": "invalid api key", "code": "invalid_api_key"}})
        if self.path.startswith("/copilot/"):
            return self._json(402, {"error": {"message": "You have no quota", "code": "quota_exceeded"}})
        model, now = req.get("model", "fake-ok"), int(time.time())
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        if not req.get("stream"):
            return self._json(200, {"id": "c1", "object": "chat.completion", "created": now, "model": model,
                                    "choices": [{"index": 0, "finish_reason": "stop",
                                                 "message": {"role": "assistant", "content": "E2E-OK"}}],
                                    "usage": usage})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta, finish, extra in (({"role": "assistant", "content": "E2E-OK"}, None, {}),
                                     ({}, "stop", {"usage": usage})):
            chunk = {"id": "c1", "object": "chat.completion.chunk", "created": now, "model": model,
                     "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **extra}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
