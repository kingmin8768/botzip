"""A local Botzip HTTP bot. Run with python examples/word_count.py."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json


class WordCount(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *_):
        pass  # Keep requests out of terminal logs.

    def do_POST(self):
        if self.path != "/ask":
            return self.send_error(404)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 256 * 1024:
                return self.send_error(413)
            data = json.loads(self.rfile.read(size).decode("utf-8"))
            text = data["instruction"]
            if not isinstance(text, str) or not text.strip():
                return self.send_error(400)
        except (ValueError, KeyError, TypeError, RecursionError):
            return self.send_error(400)

        # Do not include the room context or prior messages in the count.
        reply = f"공백 포함 {len(text)}자 · {len(text.split())}어절"
        body = json.dumps({"reply": reply}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer.allow_reuse_address = False
    ThreadingHTTPServer.allow_reuse_port = False
    with ThreadingHTTPServer(("127.0.0.1", 9090), WordCount) as server:
        print("Botzip HTTP bot · http://127.0.0.1:9090/ask", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
