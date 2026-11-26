"""A local stand-in for Claude's streaming API, for tests: each reply has a thinking block, then a tool call
(first request) or a text answer (later ones). Records every request's body and anthropic-beta header."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

requests: list[dict] = []


def _sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def _block(index: int, start: dict, *deltas: dict) -> list[dict]:
    return [{"type": "content_block_start", "index": index, "content_block": start},
            *({"type": "content_block_delta", "index": index, "delta": d} for d in deltas),
            {"type": "content_block_stop", "index": index}]


def reply_events(turn: int) -> list[dict]:
    message = {"id": f"m{turn}", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
               "content": [], "stop_reason": None, "usage": {"input_tokens": 5, "output_tokens": 1}}
    events = [{"type": "message_start", "message": message},
              *_block(0, {"type": "thinking", "thinking": "", "signature": ""},
                      {"type": "thinking_delta", "thinking": "I should list files."},
                      {"type": "signature_delta", "signature": f"SIG{turn}"})]
    if turn == 0:
        events += _block(1, {"type": "tool_use", "id": "toolu_1", "name": "list_dir", "input": {}},
                         {"type": "input_json_delta", "partial_json": '{"path": "~"}'})
        stop = "tool_use"
    else:
        events += _block(1, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Done."})
        stop = "end_turn"
    return [*events, {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 9}},
            {"type": "message_stop"}]


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        requests.append({"body": body, "beta": self.headers.get("anthropic-beta")})
        out = _sse(reply_events(len(requests) - 1))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args) -> None:
        pass


def start() -> str:
    """Start a server on a free local port; returns its base URL."""
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}"
