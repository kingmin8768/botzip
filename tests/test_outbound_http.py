import asyncio
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
import threading
import time
import unittest
from unittest.mock import patch

import outbound_http as transport


VERSION = "2025-11-25"
INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": VERSION, "capabilities": {},
                         "clientInfo": {"name": "test-client", "version": "1"}}}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def result(msg, data):
    return {"jsonrpc": "2.0", "id": msg["id"], "result": data}


class Endpoint(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", media="application/json", **headers):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.command, self.path, self.headers, data))
        with suppress(ConnectionError):
            self.server.post(self, data)

    def do_DELETE(self):
        self.server.calls.append((self.command, self.path, self.headers, None))
        self.reply(self.server.delete_status)

    def do_GET(self):
        self.reply(405)


class TransportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        self.server.calls = []
        self.server.delete_status = 204
        self.url = f"http://127.0.0.1:{self.server.server_port}/mcp"
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    async def test_authenticated_session_json_and_sse_through_real_http(self):
        tool = {"name": "echo", "inputSchema": {"type": "object",
                "properties": {"text": {"type": "string"}}, "required": ["text"]}}
        init_result = {"protocolVersion": VERSION, "capabilities": {"tools": {}},
                       "serverInfo": {"name": "local-test", "version": "1"}}
        release_stream = threading.Event()

        def post(handler, message):
            h = handler.headers
            if (handler.path != "/mcp" or h["Authorization"] != "Bearer test-only"
                    or set(v.strip() for v in h["Accept"].split(",")) != {"application/json", "text/event-stream"}
                    or h.get_content_type() != "application/json"):
                return handler.reply(400)
            if message == INITIALIZE and "MCP-Session-Id" not in h:
                return handler.reply(200, json.dumps(result(message, init_result)).encode(),
                                     **{"MCP-Session-Id": "only-this-session"})
            if h["MCP-Session-Id"] != "only-this-session" or h["MCP-Protocol-Version"] != VERSION:
                return handler.reply(400)
            if message == INITIALIZED:
                return handler.reply(202)
            if message["method"] == "tools/list":
                return handler.reply(200, json.dumps(result(message, {"tools": [tool]})).encode())
            text = message["params"]["arguments"]["text"]
            record = json.dumps(result(message, {"content": [{"type": "text", "text": text}]}),
                                ensure_ascii=False, indent=1).encode()
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            handler.send_header("Transfer-Encoding", "chunked")
            handler.end_headers()
            # Arbitrary TCP/chunk boundaries, priming, keepalive and multiline data.
            chunks = [b"\xef\xbb\xbfid: start\r\ndata:\r\n\r", b"\n: heartbeat\n\n",
                      b'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress",'
                      b'"params":{"progressToken":1,"progress":1}}\n\n',
                      b"event: message\r", b"\n" + b"\r".join(b"data: " + s for s in record.splitlines()) + b"\r\r"]
            for chunk in chunks:
                handler.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
            release_stream.wait(5)
            handler.wfile.write(b"0\r\n\r\n")

        self.server.post = post
        try:
            with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
                async with transport.session(self.url, "test-only") as (send, receive):
                    await send(INITIALIZE)
                    self.assertEqual((await receive())["result"], init_result)
                    await send(INITIALIZED)
                    await send(LIST)
                    self.assertEqual((await receive())["result"]["tools"], [tool])
                    await asyncio.wait_for(send({"jsonrpc": "2.0", "id": "call-3", "method": "tools/call",
                                                 "params": {"name": "echo", "arguments": {"text": "한글"},
                                                            "_meta": {"progressToken": 1}}}), 2)
                    self.assertEqual((await receive())["result"]["content"], [{"type": "text", "text": "한글"}])
        finally:
            release_stream.set()
        self.assertEqual([row[0] for row in self.server.calls], ["POST"] * 4 + ["DELETE"])
        cleanup = self.server.calls[-1][2]
        self.assertEqual(cleanup["MCP-Session-Id"], "only-this-session")
        self.assertEqual(cleanup["MCP-Protocol-Version"], VERSION)
        self.assertEqual(cleanup["Authorization"], "Bearer test-only")
        self.assertNotIn("MCP-Protocol-Version", self.server.calls[0][2])

    async def test_stateless_sse_initialize_and_negotiated_version(self):
        negotiated = "2025-06-18"

        def post(handler, msg):
            if msg == INITIALIZE:
                response = result(msg, {"protocolVersion": negotiated, "capabilities": {},
                                        "serverInfo": {"name": "local", "version": "1"}})
                return handler.reply(200, b"data: " + json.dumps(response).encode() + b"\n\n", "text/event-stream")
            if msg == INITIALIZED:
                return handler.reply(204)
            handler.reply(200, b'{"jsonrpc":"2.0","id":2,"error":{"code":-32601,"message":"unknown"}}')

        self.server.post = post
        async with transport.session(self.url, None) as (send, receive):
            await send(INITIALIZE)
            self.assertEqual((await receive())["id"], 1)
            await send(INITIALIZED)
            await send(LIST)
            self.assertEqual((await receive())["error"]["code"], -32601)
        self.assertEqual(len(self.server.calls), 3)
        for _, _, headers, _ in self.server.calls[1:]:
            self.assertEqual(headers["MCP-Protocol-Version"], negotiated)
            self.assertNotIn("Authorization", headers)
            self.assertNotIn("MCP-Session-Id", headers)

    async def test_server_can_wait_for_ping_before_completing_post(self):
        acknowledged = threading.Event()

        def post(handler, msg):
            if "method" not in msg:
                handler.reply(202)
                acknowledged.set()
                return
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.end_headers()
            for method in ("ping", "roots/list"):
                acknowledged.clear()
                # Request IDs belong to each sender. This server uses the client's ID too.
                server_request = {"jsonrpc": "2.0", "method": method, "id": msg["id"]}
                handler.wfile.write(b"data: " + json.dumps(server_request).encode() + b"\n\n")
                if not acknowledged.wait(2):
                    return
            handler.wfile.write(b'data: {"jsonrpc":"2.0","id":2,"result":{"tools":[]}}\n\n')

        self.server.post = post
        async with transport.session(self.url) as (send, receive):
            await send(LIST)
            self.assertEqual((await receive())["result"], {"tools": []})
        replies = [row[3] for row in self.server.calls[1:]]
        self.assertEqual(replies[0], {"jsonrpc": "2.0", "id": 2, "result": {}})
        self.assertEqual(replies[1]["error"]["code"], -32601)

    async def test_expired_session_and_unsupported_delete(self):
        def post(handler, msg):
            if msg == INITIALIZE:
                return handler.reply(200, json.dumps(result(msg, {"protocolVersion": VERSION})).encode(),
                                     **{"MCP-Session-Id": "temporary"})
            handler.reply(404)

        self.server.post = post
        self.server.delete_status = 405
        async with transport.session(self.url) as (send, receive):
            await send(INITIALIZE)
            await receive()
        async with transport.session(self.url) as (send, receive):
            await send(INITIALIZE)
            await receive()
            with self.assertRaisesRegex(RuntimeError, "404"):
                await send(LIST)
            with self.assertRaises(RuntimeError):
                await send(LIST)
        self.assertEqual([row[0] for row in self.server.calls], ["POST", "DELETE", "POST", "POST"])

    async def test_bad_replies_redirect_and_disconnect_are_never_reposted(self):
        call = {"jsonrpc": "2.0", "method": "tools/call", "id": 1, "params": {"name": "count"}}
        cases = [
            lambda h, _: h.reply(307, **{"Location": self.url + "/private-location"}),
            lambda h, _: h.reply(502, b"private-diagnostic"),
            lambda h, _: h.reply(200, b"private-diagnostic"),
            lambda h, _: h.reply(200, b'{"jsonrpc":"2.0","id":true,"result":{}}'),
            lambda h, _: h.reply(200, b'data: {"jsonrpc":"2.0","id":"1","result":{}}\n\n', "text/event-stream"),
            lambda h, _: h.reply(200, b"x" * (transport.MAX_MESSAGE + 1)),
            lambda h, _: h.connection.shutdown(socket.SHUT_RDWR),
        ]
        async with transport.session(self.url, "private-token") as (send, _):
            for index, post in enumerate(cases):
                self.server.post = post
                with self.subTest(index=index), self.assertRaises(RuntimeError) as raised:
                    await send(call)
                self.assertNotIn("private", str(raised.exception))
                self.assertEqual(len(self.server.calls), index + 1)
                self.assertEqual(self.server.calls[-1][1], "/mcp")

    async def test_total_deadline_includes_slow_stream(self):
        done = threading.Event()

        def slow(handler, _):
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.end_headers()
            try:
                while not done.is_set():
                    handler.wfile.write(b": keepalive\n\n")
                    time.sleep(0.01)
            finally:
                done.set()

        self.server.post = slow
        try:
            async with transport.session(self.url) as (send, _):
                with patch.object(transport, "TIMEOUT", 0.2), self.assertRaisesRegex(RuntimeError, "시간"):
                    await asyncio.wait_for(send(LIST), 2)
                self.assertTrue(await asyncio.to_thread(done.wait, 1))
        finally:
            done.set()
        self.assertEqual(len(self.server.calls), 1)

    async def test_tool_call_outlasts_discovery_deadline(self):
        def delayed(handler, msg):
            time.sleep(0.2)
            handler.reply(200, json.dumps(result(msg, {})).encode())

        self.server.post = delayed
        async with transport.session(self.url) as (send, receive):
            with patch.object(transport, "TIMEOUT", 0.08), patch.object(transport.team, "CALL_TIMEOUT", 1):
                await send({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                            "params": {"name": "echo", "arguments": {}}})
                self.assertEqual(await receive(), {"jsonrpc": "2.0", "id": 7, "result": {}})
                with self.assertRaisesRegex(RuntimeError, "시간"):
                    await send(LIST)

    async def test_validates_destination_token_and_actual_loopback_peer(self):
        for url, token in [("http://example.com/mcp", None), (self.url + "?secret=1", None),
                           ("https://user:private@localhost/mcp", None), (self.url, "private\r\nHeader: x")]:
            with self.subTest(url=url), self.assertRaises(ValueError) as raised:
                async with transport.session(url, token):
                    self.fail("invalid endpoint or token accepted")
            self.assertNotIn("private", str(raised.exception))
        async with transport.session(self.url, "private") as (send, _):
            with patch.object(socket.socket, "getpeername", return_value=("192.0.2.1", 80)):
                with self.assertRaisesRegex(RuntimeError, "루프백"):
                    await send(LIST)
        self.assertFalse(self.server.calls)

    async def test_cancelled_dns_lookup_cannot_send_post_later(self):
        started, release = threading.Event(), threading.Event()
        real_lookup = socket.getaddrinfo
        slots = threading.BoundedSemaphore(1)

        def delayed(*args, **kwargs):
            started.set()
            release.wait(3)
            return real_lookup(*args, **kwargs)

        async with transport.session(self.url) as (send, _):
            with patch.object(socket, "getaddrinfo", side_effect=delayed), patch.object(transport.team, "_HTTP_SLOTS", slots):
                task = asyncio.create_task(send(LIST))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 1))
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                finally:
                    release.set()
                self.assertTrue(await asyncio.to_thread(slots.acquire, timeout=2))
                slots.release()
        self.assertFalse(self.server.calls)


if __name__ == "__main__":
    unittest.main()
