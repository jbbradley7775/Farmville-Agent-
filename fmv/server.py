"""OpenAI-compatible chat endpoint, so OpenWebUI (or any OpenAI client) can talk to the market agent.

    python -m fmv serve [--host 127.0.0.1] [--port 8000]

    GET  /health
    GET  /v1/models
    POST /v1/chat/completions      stream true or false; tool calls show up as short quoted lines before the answer

Only Python's standard library. One worker thread owns the agent (its SQLite connection is single-thread), so
requests are answered one at a time. Set FMV_SERVER_KEY to require "Authorization: Bearer <key>"; it is mandatory
when you listen on anything but localhost, because the agent can fetch web pages and spend LLM credit.
"""
import json
import os
import queue
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_ID = "farmville-market-agent"


class Worker(threading.Thread):
    def __init__(self, cfg):
        super().__init__(daemon=True)
        self.cfg, self.jobs, self.ready, self.error = cfg, queue.Queue(), threading.Event(), None

    def run(self):
        try:
            from .agent import MarketAgent
            agent = MarketAgent(self.cfg)
        except Exception as e:  # noqa: BLE001
            self.error = e
            self.ready.set()
            return
        self.ready.set()
        while True:
            messages, out = self.jobs.get()
            try:
                out.put(("done", agent.ask_messages(messages, on_tool=lambda n, a: out.put(("tool", n, a)))))
            except Exception as e:  # noqa: BLE001 - show the problem in the chat instead of a bare HTTP error
                out.put(("done", f"The agent could not answer: {e}"))


def _tool_line(name, args):
    shown = ", ".join(f"{k}={v!r}" for k, v in args.items())
    return f"> Looking up: {name}({shown[:160]})\n\n"


def make_handler(worker: Worker, key: str):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # keep the console quiet
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authed(self):
            return not key or self.headers.get("Authorization", "") == f"Bearer {key}"

        def do_GET(self):  # noqa: N802
            if self.path == "/health":
                return self._send(200, {"ok": worker.error is None, "error": str(worker.error) if worker.error else None})
            if not self._authed():
                return self._send(401, {"error": {"message": "bad or missing API key"}})
            if self.path.rstrip("/") in ("/v1/models", "/models"):
                return self._send(200, {"object": "list", "data": [
                    {"id": MODEL_ID, "object": "model", "created": 0, "owned_by": "farmville-agent"}]})
            self._send(404, {"error": {"message": "not found"}})

        def do_POST(self):  # noqa: N802
            if not self._authed():
                return self._send(401, {"error": {"message": "bad or missing API key"}})
            if self.path.rstrip("/") not in ("/v1/chat/completions", "/chat/completions"):
                return self._send(404, {"error": {"message": "not found"}})
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                messages = req["messages"]
            except (ValueError, KeyError):
                return self._send(400, {"error": {"message": "expected JSON with a messages list"}})
            if not worker.ready.wait(300) or worker.error:
                return self._send(503, {"error": {"message": f"agent failed to start: {worker.error}"}})
            out = queue.Queue()
            worker.jobs.put((messages, out))
            cid, now = "chatcmpl-" + uuid.uuid4().hex[:24], int(time.time())
            if not req.get("stream"):
                text = ""
                while True:
                    item = out.get()
                    if item[0] == "done":
                        text = item[1]
                        break
                return self._send(200, {"id": cid, "object": "chat.completion", "created": now, "model": MODEL_ID,
                                        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

            def chunk(delta, finish=None):
                data = json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now, "model": MODEL_ID,
                                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})
                payload = f"data: {data}\n\n".encode()
                self.wfile.write(f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
                self.wfile.flush()
            try:
                chunk({"role": "assistant", "content": ""})
                while True:
                    try:
                        item = out.get(timeout=15)
                    except queue.Empty:
                        chunk({"content": ""})              # keep the connection alive during long tool calls
                        continue
                    if item[0] == "tool":
                        chunk({"content": _tool_line(item[1], item[2])})
                    else:
                        for i in range(0, len(item[1]), 400):
                            chunk({"content": item[1][i:i + 400]})
                        break
                chunk({}, "stop")
                done = b"data: [DONE]\n\n"
                self.wfile.write(f"{len(done):x}\r\n".encode() + done + b"\r\n0\r\n\r\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
    return H


def serve(cfg: dict, host: str = "127.0.0.1", port: int = 8000):
    key = os.environ.get("FMV_SERVER_KEY", "")
    if host not in ("127.0.0.1", "localhost", "::1") and not key:
        raise SystemExit("Refusing to listen on %s without FMV_SERVER_KEY set (the agent can fetch web pages and spend LLM credit)." % host)
    worker = Worker(cfg)
    worker.start()
    srv = ThreadingHTTPServer((host, port), make_handler(worker, key))
    print(f"{cfg['market'].get('short_name', 'Farmville')} agent chat endpoint on http://{host}:{port}/v1  (model id: {MODEL_ID}; key required: {bool(key)})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
