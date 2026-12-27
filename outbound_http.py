"""Request/reply Streamable HTTP transport for MCP's initialize-based revisions."""

import asyncio
from concurrent.futures import Future
from contextlib import asynccontextmanager, closing, suppress
import http.client
import ipaddress
import json
import re
import socket
import threading
import time

import team


TIMEOUT = 30  # Discovery also has the common client's shorter overall deadline.
MAX_MESSAGE = 512 * 1024
ACCEPT = "application/json, text/event-stream"
BAD_RESPONSE = "MCP 서버에서 올바른 JSON-RPC 응답을 받지 못했습니다."


class _HTTPError(RuntimeError):
    def __init__(self, status):
        super().__init__(f"MCP 서버의 HTTP 응답 코드는 {status}입니다.")
        self.status = status


def _decode(raw):
    try:
        message = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise RuntimeError(BAD_RESPONSE) from None
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise RuntimeError(BAD_RESPONSE)
    return message


def _matches(message, request_id):
    return (type(message.get("id")) is type(request_id) and message["id"] == request_id
            and "method" not in message and (("result" in message) != ("error" in message)))


def _sse_lines(response):
    """Split on CR, LF or CRLF even across chunks, without waiting for stream EOF."""
    pending = bytearray()
    used = 0
    after_cr = False
    first = True
    while chunk := response.read1(8192):
        used += len(chunk)
        if used > MAX_MESSAGE:
            raise RuntimeError("MCP 응답이 크기 제한을 초과했습니다.")
        if after_cr and chunk.startswith(b"\n"):
            chunk = chunk[1:]
        after_cr = chunk.endswith(b"\r")
        lines = chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
        for line in lines[:-1]:
            pending.extend(line)
            yield bytes(pending).removeprefix(b"\xef\xbb\xbf") if first else bytes(pending)
            first = False
            pending.clear()
        pending.extend(lines[-1])


def _reply(response, request_id, answer_request):
    media_type = response.headers.get_content_type()
    expected = response.length
    if expected is not None and expected > MAX_MESSAGE:
        raise RuntimeError("MCP 응답이 크기 제한을 초과했습니다.")
    if media_type == "application/json":
        raw = response.read(MAX_MESSAGE + 1)
        if len(raw) <= MAX_MESSAGE and (expected is None or len(raw) == expected):
            message = _decode(raw)
            if _matches(message, request_id):
                return message
    elif media_type == "text/event-stream":
        data = []
        event = b"message"
        for line in _sse_lines(response):
            if not line:
                if event in (b"", b"message") and any(data):
                    message = _decode(b"\n".join(data))
                    if _matches(message, request_id):
                        return message
                    if "method" in message and "id" in message:
                        answer_request(message)
                data.clear()
                event = b"message"
            else:
                field, _, value = line.partition(b":")
                if field == b"data":
                    data.append(value.removeprefix(b" "))
                elif field == b"event":
                    event = value.removeprefix(b" ")
    raise RuntimeError(BAD_RESPONSE)


async def _exchange(url, headers, body, request_id, timeout):
    # A socket timeout alone cannot bound DNS resolution or a slow-drip stream.
    # Share the team's cap on outstanding DNS/network threads; interrupt active I/O.
    deadline = time.monotonic() + timeout
    stopped = threading.Event()
    result = Future()
    sock = None

    def request(body, request_id):
        nonlocal sock
        remaining = deadline - time.monotonic()
        if stopped.is_set() or remaining <= 0:
            raise TimeoutError
        connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        with closing(connection(url.hostname, url.port, timeout=remaining)) as conn:
            conn.connect()
            previous, sock = sock, conn.sock
            try:
                if stopped.is_set() or time.monotonic() >= deadline:
                    raise TimeoutError
                if url.scheme == "http" and not ipaddress.ip_address(sock.getpeername()[0]).is_loopback:
                    raise RuntimeError("HTTP 연결은 루프백 주소만 허용합니다.")
                conn.request("DELETE" if body is None else "POST", url.path or "/", body, headers)
                with conn.getresponse() as response:
                    if not 200 <= response.status < 300:
                        raise _HTTPError(response.status)
                    reply = None
                    if body is not None:
                        if request_id is not None:
                            reply = _reply(response, request_id, answer_request)
                        elif response.status not in (202, 204) or response.read(1):
                            raise RuntimeError(BAD_RESPONSE)
                    return reply, response.headers.get_all("MCP-Session-Id", [])
            finally:
                sock = previous

    def answer_request(message):
        # The common client advertises no optional client capabilities. Answer
        # in-stream requests promptly: the server may await this POST before replying.
        if type(message["id"]) not in (str, int) or not isinstance(message["method"], str):
            raise RuntimeError(BAD_RESPONSE)
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        if message["method"] == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Client method unavailable"}
        request(json.dumps(reply, ensure_ascii=False).encode("utf-8"), None)
        if stopped.is_set() or time.monotonic() >= deadline:
            raise TimeoutError

    def run():
        try:
            if not result.set_running_or_notify_cancel():
                return
            result.set_result(request(body, request_id))
        except RuntimeError as error:
            result.set_exception(error)
        except (OSError, ValueError, http.client.HTTPException) as error:
            message = ("MCP 요청 시간이 초과되었습니다." if isinstance(error, TimeoutError)
                       else "MCP 서버에 연결하거나 응답을 읽을 수 없습니다.")
            result.set_exception(RuntimeError(message))
        finally:
            team._HTTP_SLOTS.release()

    if not team._HTTP_SLOTS.acquire(blocking=False):
        raise RuntimeError("서비스 연결이 모두 사용 중입니다.")
    try:
        threading.Thread(target=run, daemon=True).start()
    except RuntimeError:
        team._HTTP_SLOTS.release()
        raise RuntimeError("MCP 연결을 시작할 수 없습니다.") from None
    try:
        return await asyncio.wait_for(asyncio.wrap_future(result), timeout)
    except asyncio.TimeoutError:
        raise RuntimeError("MCP 요청 시간이 초과되었습니다.") from None
    finally:
        stopped.set()
        active = sock
        if not result.done() and active is not None:
            with suppress(OSError):
                active.shutdown(socket.SHUT_RDWR)


@asynccontextmanager
async def session(url, token=None):
    """Yield async send(dict), receive() -> dict. Notifications have no queued reply.

    The common client owns initialize, version negotiation and notifications/initialized.
    A failed POST is never replayed. Open a fresh context after session expiry.
    """
    endpoint = team._endpoint(url)
    headers = {"Accept": ACCEPT, "Content-Type": "application/json", "Connection": "close"}
    if token is not None:
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,8192}", token):
            raise ValueError("MCP 인증 토큰 형식을 확인하세요.")
        headers["Authorization"] = "Bearer " + token
    replies = asyncio.Queue(maxsize=16)
    lock = asyncio.Lock()
    closed = False

    async def send(message):
        nonlocal closed
        async with lock:
            if closed:
                raise RuntimeError("MCP 세션이 종료되었습니다.")
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise ValueError("MCP JSON-RPC 메시지 형식을 확인하세요.")
            method = message.get("method")
            if "method" in message:
                if not isinstance(method, str) or not method or "result" in message or "error" in message:
                    raise ValueError("MCP 요청 메서드 형식을 확인하세요.")
            elif "id" not in message or ("result" in message) == ("error" in message):
                raise ValueError("MCP JSON-RPC 응답 형식을 확인하세요.")
            if "id" in message and type(message["id"]) not in (int, str):
                raise ValueError("MCP 요청 ID 형식을 확인하세요.")
            request_id = message.get("id") if method is not None else None
            if method == "initialize" and "MCP-Protocol-Version" in headers:
                raise ValueError("MCP 세션이 이미 초기화되었습니다.")
            if request_id is not None and replies.full():
                raise RuntimeError("대기 중인 MCP 응답을 먼저 읽어 주세요.")
            try:
                body = json.dumps(message, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (ValueError, TypeError, RecursionError):
                raise ValueError("MCP JSON-RPC 메시지 형식을 확인하세요.") from None
            if len(body) > MAX_MESSAGE:
                raise ValueError("MCP 요청이 크기 제한을 초과했습니다.")
            timeout = team.CALL_TIMEOUT if method == "tools/call" else TIMEOUT
            try:
                reply, ids = await _exchange(endpoint, headers.copy(), body, request_id, timeout)
            except _HTTPError as error:
                if error.status == 404 and "MCP-Session-Id" in headers:
                    headers.pop("MCP-Session-Id")
                    closed = True
                raise
            if reply is None:
                return
            if method == "initialize" and "result" in reply:
                if ids:
                    if len(ids) != 1 or not re.fullmatch(r"[!-~]{1,8192}", ids[0]):
                        raise RuntimeError(BAD_RESPONSE)
                    headers["MCP-Session-Id"] = ids[0]
                init = reply["result"]
                version = init.get("protocolVersion") if isinstance(init, dict) else None
                if not isinstance(version, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", version):
                    raise RuntimeError(BAD_RESPONSE)
                headers["MCP-Protocol-Version"] = version
            replies.put_nowait(reply)

    async def receive():
        if closed:
            raise RuntimeError("MCP 세션이 종료되었습니다.")
        try:
            return await asyncio.wait_for(replies.get(), TIMEOUT)
        except asyncio.TimeoutError:
            raise RuntimeError("MCP 응답 대기 시간이 초과되었습니다.") from None

    try:
        yield send, receive
    finally:
        closed = True
        async with lock:
            if "MCP-Session-Id" in headers:
                with suppress(RuntimeError):
                    await _exchange(endpoint, headers, None, None, min(3, TIMEOUT))
