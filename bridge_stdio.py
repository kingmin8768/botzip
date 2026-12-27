"""Botzip MCP server. The local host launches this script with its pairing environment."""

from http.client import HTTPConnection, HTTPException
import json
import os
import re
import sys


VERSIONS = ("2025-11-25", "2025-06-18", "2024-11-05")
MAX_LINE = 65536
TOOLS = [
    {"name": "botzip_inbox", "description": "Get pending requests for this connection's invited bots.",
     "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
         "limit": {"type": "integer", "minimum": 1, "maximum": 8}}}},
    {"name": "botzip_reply", "description": "Answer one assigned Botzip turn in its room.",
     "inputSchema": {"type": "object", "additionalProperties": False, "required": ["turn", "reply"],
                     "properties": {"turn": {"type": "integer", "minimum": 1},
                                    "reply": {"type": "string", "minLength": 1, "maxLength": 4000}}}},
]


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Session:
    def __init__(self, port, token):
        self.port = port
        self.token = token
        self.version = None
        self.initialized = False

    def post(self, operation, payload):
        # Fixed destinations, direct TCP, no proxy discovery or redirect following.
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("POST", "/api/bridge/" + operation, json.dumps(payload).encode("ascii"),
                         {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Botzip returned HTTP {response.status}.")
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError
            return value
        except (OSError, HTTPException):
            raise RuntimeError("Cannot reach the local Botzip hub on the configured port.") from None
        except (ValueError, RecursionError):
            raise RuntimeError("Invalid response from the local Botzip hub.") from None
        finally:
            conn.close()

    def request(self, method, params):
        if method == "ping":
            return {}
        if method == "initialize":
            if self.version:
                raise RpcError(-32600, "Session already initialized.")
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                raise RpcError(-32602, "Missing protocolVersion.")
            self.version = version if version in VERSIONS else VERSIONS[0]
            return {"protocolVersion": self.version, "capabilities": {"tools": {}},
                    "serverInfo": {"name": "botzip", "version": "1.0"}}
        if method not in ("tools/list", "tools/call"):
            raise RpcError(-32601, "Method not found.")
        if not self.version:
            raise RpcError(-32600, "Initialize the session first.")
        if method == "tools/list":
            return {"tools": TOOLS}
        name = params.get("name")
        arguments = params.get("arguments", {})
        if name not in ("botzip_inbox", "botzip_reply") or not isinstance(arguments, dict):
            raise RpcError(-32602, "Unknown tool or invalid arguments.")
        try:
            value = self.post(name.removeprefix("botzip_"), arguments)
        except RuntimeError as exc:
            return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}
        if self.version != "2024-11-05":
            result["structuredContent"] = value
        return result

    def dispatch(self, message):
        request_id = None
        try:
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise RpcError(-32600, "Invalid JSON-RPC request.")
            method = message.get("method")
            if not isinstance(method, str):
                raise RpcError(-32600, "Expected a method.")
            if "id" not in message:
                if method == "notifications/initialized" and self.version and not self.initialized:
                    self.initialized = True
                    try:
                        self.post("hello", {})
                    except RuntimeError:
                        # Notifications have no response; tool calls report transport failures.
                        pass
                return None
            if type(message["id"]) not in (str, int):
                raise RpcError(-32600, "Invalid request ID.")
            request_id = message["id"]
            params = message.get("params", {})
            if not isinstance(params, dict):
                raise RpcError(-32602, "Expected a parameters object.")
            return {"jsonrpc": "2.0", "id": request_id, "result": self.request(method, params)}
        except RpcError as exc:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": exc.code, "message": str(exc)}}


def main():
    port = os.environ.get("BOTZIP_BRIDGE_PORT", "")
    token = os.environ.get("BOTZIP_BRIDGE_TOKEN", "")
    if (not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535
            or not re.fullmatch(r"[0-9a-f]{64}", token)):
        sys.exit("Set BOTZIP_BRIDGE_PORT and BOTZIP_BRIDGE_TOKEN from the local pairing config.")
    session = Session(int(port), token)
    stream = sys.stdin.buffer
    while line := stream.readline(MAX_LINE + 1):
        try:
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_LINE + 1)
                raise ValueError
            response = session.dispatch(json.loads(line.decode("utf-8")))
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON line."}}
        if response is not None:
            sys.stdout.buffer.write(json.dumps(response).encode("ascii") + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
