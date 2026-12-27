"""Headless MCP client and the built-in one-tool Codex stdio server."""

import asyncio
from contextlib import asynccontextmanager
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile


PROFILE = "outbound-mcp.local.json"
SCRIPT = str(Path(__file__).resolve())
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
DISCOVERY_TIMEOUT = 15
CALL_TIMEOUT = 120
MAX_MESSAGE = 512 * 1024
MAX_TOTAL = 4 * 1024 * 1024
MAX_PROMPT = 96000
MAX_REPLY = 16000
BAD_CONFIG = f"{PROFILE}의 필드, 경로 및 쓰기 권한을 확인하세요."
BAD_SCHEMA = "MCP 도구 스키마와 고정 인수가 호환되지 않습니다."
BAD_PROTOCOL = "MCP 서버의 프로토콜 응답을 확인하세요."
BAD_RESULT = "MCP 도구에서 완성된 텍스트 답변을 받지 못했습니다."
CODEX_TOOL = {"name": "codex", "description": "로컬 Codex에 읽기 전용으로 질문합니다.",
              "inputSchema": {"type": "object", "required": ["prompt"], "additionalProperties": False,
                              "properties": {"prompt": {"type": "string", "minLength": 1,
                                                        "maxLength": MAX_PROMPT}}}}


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _name(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable() and value.strip() == value


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.strip() and "\0" not in value


def _profiles(data_dir):
    from subscription import _known_command

    command = _known_command("codex")
    entries = {"codex": ("Codex CLI · Botzip MCP", [sys.executable, "-I", SCRIPT, "--codex", *command]
                         if command else [], {"codex": {"field": "prompt", "args": []}}, [])}
    path = Path(data_dir) / PROFILE
    try:
        info = path.lstat()
    except FileNotFoundError:
        return entries
    try:
        if (not stat.S_ISREG(info.st_mode) or (os.name != "nt" and any(
                item.st_uid != os.getuid() or item.st_mode & 0o022 for item in (info, path.parent.stat())))):
            raise ValueError
        with path.open("rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            raise ValueError
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict) or data.keys() != {"servers"} or not isinstance(data["servers"], list):
            raise ValueError
        if len(data["servers"]) > 32:
            raise ValueError
        for row in data["servers"]:
            required = {"id", "label", "executable", "tools"}
            if not isinstance(row, dict) or not required <= row.keys() or row.keys() - required - {"args","env_vars"}:
                raise ValueError
            env_vars = row.get("env_vars", [])
            if (not isinstance(env_vars, list) or len(env_vars) > 32
                    or not all(isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,127}", k)
                               for k in env_vars) or len(set(env_vars)) != len(env_vars)):
                raise ValueError
            key, label, rules = row["id"], row["label"], row["tools"]
            if (not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", key)
                    or key in entries or not _name(label) or not _text(row["executable"], 2048)):
                raise ValueError
            exe = Path(row["executable"])
            argv = row.get("args", [])
            if (not exe.is_absolute() or (os.name == "nt" and (exe.suffix.lower() != ".exe"
                                                               or exe.drive.startswith("\\\\")))
                    or not isinstance(argv, list) or len(argv) > 32
                    or any(not isinstance(arg, str) or "\0" in arg or len(arg) > 2048 for arg in argv)):
                raise ValueError
            if not isinstance(rules, dict) or not 0 < len(rules) <= 64:
                raise ValueError
            for tool, rule in rules.items():
                if (not _name(tool) or not isinstance(rule, dict) or rule.keys() - {"field", "args"}
                        or not _name(rule.get("field"))):
                    raise ValueError
                fields = rule.get("args", [])
                if (not isinstance(fields, list) or len(fields) > 64 or rule["field"] in fields
                        or not all(_name(field) for field in fields) or len(set(fields)) != len(fields)):
                    raise ValueError
            _json(row)  # Reject invalid Unicode before exposing labels or executing argv.
            entries[key] = (label, [str(exe), *argv] if exe.is_file() and os.access(exe, os.X_OK) else [],
                            rules, env_vars)
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError(BAD_CONFIG) from None
    return entries


def local_servers(data_dir):
    return [{"id": key, "label": label, "installed": bool(cmd)}
            for key, (label, cmd, _, _) in _profiles(data_dir).items()]


def _environment(local, supplied):
    keep = {"PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR",
            "PROGRAMDATA", "PROGRAMFILES", "COMSPEC", "PATHEXT", "USERNAME", "USER", "LOGNAME",
            "HOMEDRIVE", "HOMEPATH", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
            "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS"}
    if local == "codex":
        keep.update({"HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "CODEX_HOME"})
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    env.update(supplied)
    return env


def _windows_supervise(command):
    # The wrapper joins a kill-on-close job *before* starting the trusted
    # executable. Children remain in the job even if their immediate parent exits.
    import ctypes as ct
    from ctypes import wintypes as w

    class BasicLimits(ct.Structure):
        _fields_ = [("process_time", ct.c_int64), ("job_time", ct.c_int64), ("flags", w.DWORD),
                    ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t), ("processes", w.DWORD),
                    ("affinity", ct.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class ExtendedLimits(ct.Structure):
        _fields_ = [("basic", BasicLimits), ("io_counts", ct.c_uint64 * 6), ("memory", ct.c_size_t * 4)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    job = w.HANDLE(kernel.CreateJobObjectW(None, None))
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not job or not kernel.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, w.HANDLE(-1))):
        return 1
    return subprocess.call(command, stdin=sys.stdin.buffer, stdout=sys.stdout.buffer, stderr=subprocess.DEVNULL)


@asynccontextmanager
async def _stdio(command, env):
    with tempfile.TemporaryDirectory(prefix="botzip-mcp-") as cwd:
        if os.name == "nt":
            command = [sys.executable, "-I", SCRIPT, "--supervise", *command]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW}
        else:
            options = {"start_new_session": True}
        proc = await asyncio.create_subprocess_exec(*command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                    stderr=subprocess.DEVNULL, limit=MAX_MESSAGE, cwd=cwd,
                                                    env=env, **options)

        async def send(msg):
            # ASCII JSON escapes preserve Unicode even in a Windows program
            # reading redirected stdin with its legacy system code page.
            line = json.dumps(msg, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")
            if len(line) + 1 > MAX_MESSAGE:
                raise ValueError("MCP 요청 크기가 제한을 초과했습니다.")
            proc.stdin.write(line + b"\n")
            await proc.stdin.drain()

        async def receive():
            line = await proc.stdout.readline()
            if not line or len(line) > MAX_MESSAGE:
                raise RuntimeError(BAD_PROTOCOL)
            return json.loads(line.decode("utf-8"))

        try:
            yield send, receive
        finally:
            proc.stdin.close()
            try:
                if os.name != "nt":
                    os.killpg(proc.pid, signal.SIGKILL)
                elif proc.returncode is None:
                    proc.kill()
            except ProcessLookupError:
                pass

            async def reap():
                while await proc.stdout.read(8192):
                    pass
                await proc.wait()

            await asyncio.wait_for(reap(), 2)


class _Rpc:
    def __init__(self, send, receive):
        self.send, self.receive = send, receive
        self.seq = self.bytes = self.messages = 0

    async def request(self, method, params):
        self.seq += 1
        await self.send({"jsonrpc": "2.0", "id": self.seq, "method": method, "params": params})
        while True:
            msg = await self.receive()
            size = len(_json(msg))
            self.bytes += size
            self.messages += 1
            if (size > MAX_MESSAGE or self.bytes > MAX_TOTAL or self.messages > 1024
                    or not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"):
                raise RuntimeError(BAD_PROTOCOL)
            if "method" in msg:
                if "id" in msg:
                    response = ({"result": {}} if msg["method"] == "ping" else
                                {"error": {"code": -32601, "message": "Client method unavailable"}})
                    await self.send({"jsonrpc": "2.0", "id": msg["id"], **response})
                continue
            if type(msg.get("id")) is not int or msg["id"] != self.seq:
                continue
            if "error" in msg or not isinstance(msg.get("result"), dict):
                raise RuntimeError("MCP 서버가 요청을 거절했거나 결과를 반환하지 않았습니다.")
            return msg["result"]

    async def tools(self):
        hello = await self.request("initialize", {"protocolVersion": VERSIONS[0], "capabilities": {},
                                                  "clientInfo": {"name": "botzip", "version": "1"}})
        if (hello.get("protocolVersion") not in VERSIONS or not isinstance(hello.get("capabilities"), dict)
                or not isinstance(hello["capabilities"].get("tools"), dict)):
            raise RuntimeError("호환되는 MCP 도구 서버가 필요합니다.")
        await self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        catalog, cursors, params = {}, set(), {}
        for _ in range(16):
            page = await self.request("tools/list", params)
            if not isinstance(page.get("tools"), list) or len(catalog) + len(page["tools"]) > 256:
                raise RuntimeError(BAD_PROTOCOL)
            for tool in page["tools"]:
                if not isinstance(tool, dict) or not _name(tool.get("name")) or tool["name"] in catalog:
                    raise RuntimeError(BAD_PROTOCOL)
                catalog[tool["name"]] = tool
            cursor = page.get("nextCursor")
            if cursor is None:
                return catalog
            if not _text(cursor, 4096) or cursor in cursors:
                raise RuntimeError(BAD_PROTOCOL)
            cursors.add(cursor)
            params = {"cursor": cursor}
        raise RuntimeError("MCP 도구 목록의 페이지 제한을 초과했습니다.")


# Small, fail-closed JSON Schema subset. Never resolve a remote reference or
# run a server-supplied regex inside the hub.
_TYPES = {"null", "boolean", "string", "integer", "number", "object", "array"}
_KEYS = {"$schema", "title", "description", "default", "examples", "type", "enum", "const",
         "properties", "required", "additionalProperties", "items", "minItems", "maxItems",
         "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}


def _types(schema):
    if "anyOf" in schema:
        return [t for variant in schema["anyOf"] for t in _types(variant)]
    t = schema.get("type")
    return t if isinstance(t, list) else [t]


def _supported(schema, depth=0):
    if isinstance(schema, dict) and "anyOf" in schema:
        variants = schema["anyOf"]
        return (depth <= 8 and not schema.keys() - {"anyOf", "title", "description", "default", "examples"}
                and isinstance(variants, list) and 0 < len(variants) <= 16
                and all(_supported(v, depth + 1) for v in variants))
    if not isinstance(schema, dict) or depth > 8 or schema.keys() - _KEYS:
        return False
    types = _types(schema)
    if not types or any(not isinstance(t, str) or t not in _TYPES for t in types):
        return False
    props, required = schema.get("properties", {}), schema.get("required", [])
    if (not isinstance(props, dict) or len(props) > 128 or not isinstance(required, list)
            or not all(_name(k) and k in props for k in required)
            or not all(_name(k) and _supported(v, depth + 1) for k, v in props.items())
            or not isinstance(schema.get("additionalProperties", True), bool)):
        return False
    for key in ("minItems", "maxItems", "minLength", "maxLength"):
        if key in schema and (type(schema[key]) is not int or schema[key] < 0):
            return False
    for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        if key in schema and type(schema[key]) not in (int, float):
            return False
    return (("items" not in schema or _supported(schema["items"], depth + 1))
            and ("enum" not in schema or isinstance(schema["enum"], list) and bool(schema["enum"])))


def _equal(a, b):
    # JSON booleans compare differently from Python's True == 1.
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(_equal(v, b[k]) for k, v in a.items())
    return a == b


def _matches(value, schema):
    if "anyOf" in schema:
        return any(_matches(value, variant) for variant in schema["anyOf"])
    types = _types(schema)
    kind = {type(None): "null", bool: "boolean", str: "string", int: "integer", float: "number",
            list: "array", dict: "object"}.get(type(value))
    if kind not in types and not (kind == "integer" and "number" in types) and not (
            kind == "number" and "integer" in types and value.is_integer()):
        return False
    if "const" in schema and not _equal(value, schema["const"]):
        return False
    if "enum" in schema and not any(_equal(value, choice) for choice in schema["enum"]):
        return False
    if kind == "object":
        props = schema.get("properties", {})
        return (set(schema.get("required", [])) <= value.keys() and all(
            _matches(v, props[k]) if k in props else schema.get("additionalProperties", True)
            for k, v in value.items()))
    if kind == "array":
        return (schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", math.inf)
                and ("items" not in schema or all(_matches(v, schema["items"]) for v in value)))
    if kind == "string":
        return schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", math.inf)
    if kind in ("integer", "number"):
        return (schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
                and schema.get("exclusiveMinimum", -math.inf) < value < schema.get("exclusiveMaximum", math.inf))
    return True


def _prompt_field(s):
    if "anyOf" in s:
        return any(_prompt_field(v) for v in s["anyOf"])
    return ("string" in _types(s) and "const" not in s and "enum" not in s
            and max(1, s.get("minLength", 0)) <= min(MAX_PROMPT, s.get("maxLength", MAX_PROMPT)))


def _redact(text, secrets):
    if not secrets:
        return text
    return re.sub("|".join(re.escape(s) for s in secrets), "…", text)


def _tools(catalog, rules, secrets):
    available = {}
    for name, tool in catalog.items():
        if (rules is not None and name not in rules) or any(value in name for value in secrets):
            continue
        schema = tool.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            continue
        props = schema.get("properties", {})
        if not isinstance(props, dict) or len(props) > 128:
            continue
        # An unsupported optional property may simply be omitted. Only
        # validated properties can participate in the selected call.
        supported = {k: v for k, v in props.items() if _name(k) and _supported(v)}
        if not _supported({**schema, "properties": supported}):
            continue
        fields = [k for k, s in supported.items() if _prompt_field(s) and not any(v in k for v in secrets)]
        if rules is not None:
            rule = rules[name]
            fields = [k for k in fields if k == rule["field"] and set(schema.get("required", []))
                      <= {k, *rule.get("args", [])}]
        if fields:
            desc = tool.get("description", "")
            desc = _redact(desc, secrets) if isinstance(desc, str) else ""
            available[name] = {"name": name, "fields": fields, "description": desc[:1000]}
    return available


def _bridge_answer(tool, data):
    if not isinstance(data, dict):
        raise RuntimeError(BAD_RESULT)
    if tool == "muse_chat":
        job = data.get("job")
        if not isinstance(job, dict):
            raise RuntimeError(BAD_RESULT)
        status = job.get("status")
        if status == "needs_review":
            raise RuntimeError("Muse 앱에서 요청을 확인해 주세요.")
        if status in ("queued", "running"):
            raise RuntimeError("Muse가 아직 작업 중입니다. Muse 앱에서 결과를 확인하세요.")
        answer = job.get("result")
        return answer.get("text") if status == "succeeded" and isinstance(answer, dict) else None

    status = data.get("status")
    if status == "needs_input":
        raise RuntimeError("Grok Bot 앱에서 요청을 확인해 주세요.")
    if status == "timeout":
        raise RuntimeError("Grok Bot 응답 시간이 초과되었습니다.")
    messages = data.get("messages")
    if status != "done" or not isinstance(messages, list):
        raise RuntimeError(BAD_RESULT)
    return "\n\n".join(message["text"] for message in messages if isinstance(message, dict)
                       and message.get("role") == "assistant" and not message.get("streaming")
                       and _text(message.get("text"), MAX_REPLY))


def _answer(result, tool=None):
    if result.get("isError", False) is not False:
        raise RuntimeError("MCP 도구가 오류를 반환했습니다.")
    obj = result.get("structuredContent")
    bridge = tool in ("muse_chat", "grokbot_ask")
    text = next((obj[k] for k in ("reply", "answer", "text", "content")
                 if _text(obj.get(k), MAX_REPLY)), "") if isinstance(obj, dict) else ""
    if not text and not (bridge and isinstance(obj, dict)):
        parts = result.get("content")
        if not isinstance(parts, list):
            raise RuntimeError(BAD_RESULT)
        text = "\n".join(p["text"] for p in parts if isinstance(p, dict) and p.get("type") == "text"
                         and isinstance(p.get("text"), str))
    if bridge:
        if not isinstance(obj, dict):
            try:
                obj = json.loads(text.rsplit("\n\n", 1)[-1] if tool == "muse_chat" else text)
            except json.JSONDecodeError:
                raise RuntimeError(BAD_RESULT) from None
        text = _bridge_answer(tool, obj)
    if not _text(text, MAX_REPLY):
        raise RuntimeError(BAD_RESULT)
    return text.strip()


async def _operate(spec, token, data_dir, action, prompt):
    from team import _endpoint

    if (not isinstance(spec, dict) or spec.get("kind") != "mcp" or ("local" in spec) == ("url" in spec)
            or spec.keys() - {"kind", "local", "url", "tool", "field", "args",
                              "name", "role", "connection_id", "source_id", "status"}):
        raise ValueError("MCP 서버 하나와 지원되는 연결 필드를 선택하세요.")
    args = spec.get("args", {})
    if not isinstance(args, dict) or len(_json(args)) > 16384:
        raise ValueError(BAD_SCHEMA)
    if action != "discover" and (not _name(spec.get("tool")) or not _name(spec.get("field"))
                                 or spec["field"] in args):
        raise ValueError(BAD_SCHEMA)
    if action == "call" and not _text(prompt, MAX_PROMPT):
        raise ValueError("MCP 질문 크기와 형식을 확인하세요.")
    rules, secrets = None, ()
    if "local" in spec:
        if token not in (None, "") or not isinstance(spec["local"], str):
            raise ValueError("로컬 MCP 서버는 등록한 ID로 선택하세요.")
        entry = _profiles(data_dir).get(spec["local"])
        if not entry or not entry[1]:
            raise ValueError("등록되어 있고 설치된 로컬 MCP 서버를 선택하세요.")
        _, command, rules, names = entry
        supplied = {k: os.environ.get(k, "") for k in names}
        if any(not value for value in supplied.values()):
            raise ValueError("로컬 프로필에 지정한 환경 변수를 허브 프로세스에 설정하세요.")
        secrets = tuple(sorted(set(supplied.values()), key=len, reverse=True))
        session = _stdio(command, _environment(spec["local"], supplied))
    else:
        _endpoint(spec["url"])
        if token not in (None, "") and (not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,8192}", token)):
            raise ValueError("MCP 인증 값을 확인하세요.")
        import outbound_http
        secrets = (token,) if token else ()
        session = outbound_http.session(spec["url"], token or None)

    async with session as (send, receive):
        rpc = _Rpc(send, receive)
        catalog = await rpc.tools()
        available = _tools(catalog, rules, secrets)
        if action == "discover":
            return list(available.values())
        tool, field = spec["tool"], spec["field"]
        if field not in available.get(tool, {}).get("fields", []):
            raise ValueError("서버에서 제공하고 이 연결에 허용된 도구와 질문 필드를 선택하세요.")
        schema = catalog[tool]["inputSchema"]
        props = schema["properties"]
        allowed = props if rules is None else rules[tool].get("args", [])
        if (args.keys() - set(allowed) or args.keys() - props.keys()
                or set(schema.get("required", [])) - args.keys() - {field}
                or any(not _supported(props[k]) or not _matches(v, props[k]) for k, v in args.items())):
            raise ValueError(BAD_SCHEMA)
        if action == "verify":
            return None
        if not _matches(prompt, props[field]):
            raise ValueError(BAD_SCHEMA)
        result = await rpc.request("tools/call", {"name": tool, "arguments": {**args, field: prompt}})
        return _redact(_answer(result, tool), secrets)


def _sync(spec, token, data_dir, action, prompt=None):
    timeout = CALL_TIMEOUT if action == "call" else DISCOVERY_TIMEOUT
    try:
        return asyncio.run(asyncio.wait_for(_operate(spec, token, data_dir, action, prompt), timeout))
    except asyncio.TimeoutError:
        raise RuntimeError("MCP 응답 시간이 초과되었습니다.") from None
    except (OSError, UnicodeError, RecursionError, json.JSONDecodeError):
        raise RuntimeError(BAD_PROTOCOL) from None


def discover(spec, token, data_dir):
    return _sync(spec, token, data_dir, "discover")


def verify(spec, token, data_dir):
    return _sync(spec, token, data_dir, "verify")


def call(spec, token, data_dir, prompt):
    return _sync(spec, token, data_dir, "call", prompt)


def _codex_answer(command, prompt):
    # The MCP schema has no configuration slots. All switches, cwd and output
    # location belong to the server; only stdin contains the caller's question.
    with tempfile.TemporaryDirectory(prefix="botzip-codex-") as folder:
        output = Path(folder) / "reply.txt"
        cmd = [*command, "-a", "never", "exec", "--sandbox", "read-only", "--ignore-user-config",
               "--ignore-rules", "--ephemeral", "--skip-git-repo-check", "-c", 'web_search="disabled"',
               "-c", "features.apps=false", "-c", "features.plugins=false", "-c", "features.shell_tool=false",
               "-c", "features.unified_exec=false", "-c", "features.multi_agent=false",
               "--output-last-message", str(output), "-"]
        run = subprocess.run(cmd, cwd=folder, input=prompt.encode(), stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=CALL_TIMEOUT)
        if run.returncode:
            raise RuntimeError(BAD_RESULT)
        with output.open("rb") as f:
            raw = f.read(4 * MAX_REPLY + 1)
        text = raw.decode().strip()
        if len(raw) > 4 * MAX_REPLY or not _text(text, MAX_REPLY):
            raise RuntimeError(BAD_RESULT)
        return text


def _codex_server(command):
    initialized = ready = False
    while line := sys.stdin.buffer.readline(MAX_MESSAGE + 1):
        if len(line) > MAX_MESSAGE:
            return 1
        msg = json.loads(line.decode())
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return 1
        method, params = msg.get("method"), msg.get("params", {})
        if "id" not in msg:
            if method == "notifications/initialized" and initialized:
                ready = True
            continue
        if not isinstance(params, dict):
            return 1
        if method == "initialize" and not initialized:
            initialized = True
            version = params.get("protocolVersion")
            reply = {"result": {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                                "serverInfo": {"name": "botzip-codex", "version": "1"},
                                "capabilities": {"tools": {}}}}
        elif method == "ping":
            reply = {"result": {}}
        elif ready and method == "tools/list":
            reply = {"result": {"tools": [CODEX_TOOL]}}
        elif ready and method == "tools/call":
            arguments = params.get("arguments")
            if (params.get("name") != "codex" or not isinstance(arguments, dict)
                    or arguments.keys() != {"prompt"} or not _text(arguments["prompt"], MAX_PROMPT)):
                reply = {"error": {"code": -32602, "message": "Invalid tool or arguments"}}
            else:
                try:
                    answer = _codex_answer(command, arguments["prompt"])
                    reply = {"result": {"content": [{"type": "text", "text": answer}]}}
                except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
                    reply = {"result": {"isError": True, "content": [{"type": "text", "text": "Codex failed"}]}}
        else:
            reply = {"error": {"code": -32601, "message": "Method unavailable"}}
        sys.stdout.buffer.write(_json({"jsonrpc": "2.0", "id": msg["id"], **reply}) + b"\n")
        sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--codex":
        sys.exit(_codex_server(sys.argv[2:]))
    if len(sys.argv) >= 3 and sys.argv[1] == "--supervise" and os.name == "nt":
        sys.exit(_windows_supervise(sys.argv[2:]))
    sys.exit(2)
