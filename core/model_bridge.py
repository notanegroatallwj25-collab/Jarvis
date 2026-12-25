"""A private door on this PC to Jarvis's model pool, for a helper program that wants one OpenAI-style AI address (Freefall).

The helper gets the address and a password made new at every start, never one of the real keys. Only 127.0.0.1 can reach it."""
import hmac, json, os, re, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from core import config, llm, vault
from core.logger import log_action

# Only models that really pointed at the right buttons, in English and Arabic pages (measured 24 Dec 2026). Groq's qwen3.8, Cohere's
# vision models and Cloudflare's mistral-small see too, but point at the wrong place: they would click wrong things.
MODELS = ["gemini:gemini-3.5-flash-lite", "gemini:gemini-flash-lite-latest", "gemini:gemini-3.1-flash-lite", "gemini:gemini-4-hydrogen",
          "gemini:gemini-helium", "gemini:gemini-4-helium"]
careful = False                           # True: the strong ones first (a job that did not work out at once)
NAME = "jarvis-gemini"                    # "gemini" in the name tells Freefall that positions come as 0-1000
MAX_BODY = 20_000_000
_KEYS = re.compile(r"^(GEMINI|GOOGLE_API|OPENAI|ANTHROPIC|CLAUDE|OPENROUTER|DEEPSEEK|DASHSCOPE|TYPESAFE|DEEPGRAM|AI_GATEWAY|FREEFALL|JARVIS)_", re.I)


def ask(messages):
    """(text, model). Raises when no model that can see is free: never a blind guess."""
    msg, who = llm.chat(messages, None, "fast", only=MODELS[3:][::-1] + MODELS[:3] if careful else MODELS)
    text = llm.THOUGHT.sub("", msg.get("content") or "").strip()
    m = re.fullmatch(r"```\w*\s*(.*?)\s*```", text, re.S)
    text = m.group(1) if m else text
    if not text:
        raise RuntimeError("empty answer")
    return text, who


def make_server(token, ask=ask):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except ConnectionError:                      # Freefall stopped before the answer came
                self.close_connection = True

        def do_POST(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]           # a web page must not reach it by a trick
            good = hmac.compare_digest((self.headers.get("Authorization") or "").encode(), f"Bearer {token}".encode())
            self.close_connection = True
            try:
                size = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(size) if 0 < size <= MAX_BODY else b""     # read first: else Windows cuts the line before the answer
                if host != "127.0.0.1" or not good:
                    return self._send(401, {"error": {"message": "not allowed"}})
                if self.path != "/v1/chat/completions":
                    raise ValueError
                body = json.loads(raw)
                messages = body["messages"]
            except (ValueError, KeyError, TypeError):
                return self._send(400, {"error": {"message": "bad request"}})
            t = time.time()
            try:
                text, who = ask(messages)
            except Exception as e:
                log_action("BRIDGE", f"no answer after {time.time() - t:.1f}s: {type(e).__name__}: {str(e)[:200]}")
                return self._send(503, {"error": {"message": "All free models that can see are busy. Try again in a minute."}})
            log_action("BRIDGE", f"{who} answered in {time.time() - t:.1f}s")
            base = {"id": "chat-" + secrets.token_hex(6), "created": int(t), "model": NAME}
            if body.get("stream"):
                part = lambda delta, end=None: b"data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [
                    {"index": 0, "delta": delta, "finish_reason": end}]}).encode() + b"\n\n"
                return self._send(200, part({"role": "assistant", "content": text}) + part({}, "stop") + b"data: [DONE]\n\n", "text/event-stream")
            self._send(200, {**base, "object": "chat.completion", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    return server


def clean_env():
    """The environment for the helper program, without any of the real keys."""
    known = {p.get("key_env") for p in config.get("models.providers").values()}
    return {k: v for k, v in os.environ.items()
            if not (vault.is_secret(k) or _KEYS.match(k) or re.sub(r"_\d+$", "", k) in known)}


_running, _lock = None, threading.Lock()


def address():
    """(base url, password). Starts the door the first time it is needed; it ends with Jarvis."""
    global _running
    with _lock:
        if _running is None:
            token = secrets.token_urlsafe(32)
            server = make_server(token)
            threading.Thread(target=server.serve_forever, daemon=True, name="model-bridge").start()
            _running = f"http://127.0.0.1:{server.server_address[1]}/v1", token
        return _running
