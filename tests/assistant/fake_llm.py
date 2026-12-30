# Fake OpenAI-compatible server: records requests so we can see which tools Hermes exposes.
# The model name chooses how it behaves: fake, slow, clarify, e401, e402, e404, e429, e500.
import http.server
import json
import os
import sys
import time

LOG = sys.argv[2]
TEXT = os.environ.get("FAKE_TEXT") or "Jawaban uji dari **model palsu**.\n```bash\necho nex-ok\n```\nSelesai."
ERRORS = {"e401": "Incorrect API key provided", "e402": "Insufficient Balance", "e404": "The model does not exist",
          "e429": "Rate limit reached", "e500": "Internal error"}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, data):
        b = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.reply(200, {"object": "list", "data": [{"id": "fake", "object": "model", "context_length": 131072}]})

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        messages, model = d.get("messages") or [{}], d.get("model", "")
        with open(LOG, "a") as f:
            f.write(json.dumps({"path": self.path, "key": self.headers.get("authorization", ""), "model": model, "stream": bool(d.get("stream")),
                                "tools": [t["function"]["name"] for t in d.get("tools", []) or []], "roles": [m.get("role") for m in messages],
                                "system": str(messages[0].get("content"))[:9000] if messages[0].get("role") == "system" else "",
                                "last": str(messages[-1])[:3000]}) + "\n")
        if model in ERRORS:
            return self.reply(int(model[1:]), {"error": {"message": ERRORS[model], "type": "error", "code": model}})
        call = None
        if model == "clarify" and messages[-1].get("role") != "tool":
            call = [{"index": 0, "id": "c1", "type": "function", "function": {"name": "clarify", "arguments": json.dumps({"question": "Laptop merek apa?"})}}]
        message = {"role": "assistant", "content": None, "tool_calls": call} if call else {"role": "assistant", "content": TEXT}
        why = "tool_calls" if call else "stop"
        if not d.get("stream"):
            return self.reply(200, {"id": "x", "object": "chat.completion", "created": 1, "model": model, "choices": [
                {"index": 0, "message": message, "finish_reason": why}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        parts = [message] if call else [{"role": "assistant", "content": ""}] + [{"content": TEXT[i:i + 8]} for i in range(0, len(TEXT), 8)]
        for c in parts + [{}]:
            self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 1, "model": model, "choices": [
                {"index": 0, "delta": c, "finish_reason": None if c else why}]}) + "\n\n").encode())
            self.wfile.flush()
            time.sleep(0.4 if model == "slow" else 0)
        self.wfile.write(b"data: [DONE]\n\n")


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
