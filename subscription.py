"""Local single-user CLI runners. Only IDs cross the browser boundary."""

import asyncio
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import tempfile


TIMEOUT = 120
MAX_LINE = 128 * 1024
MAX_TRAFFIC = 2 * 1024 * 1024
MAX_RESULT = 16000
CONFIG = "subscription-runners.json"
ID = re.compile(r"[a-z][a-z0-9_-]{0,47}")
INVALID_CONFIG = f"{CONFIG}의 형식, 소유자 및 쓰기 권한을 확인하세요."
INVALID_REPLY = "CLI에서 완성된 텍스트 답변을 받지 못했습니다."
INVALID_MODE = "허용 목록과 실행기의 읽기 전용 ACP 모드를 확인하세요."
CLAUDE_ARGS = ["--safe-mode", "-p", "--output-format", "json", "--tools", "",
               "--strict-mcp-config", "--disallowedTools", "mcp__*", "--permission-mode",
               "dontAsk", "--disable-slash-commands", "--no-session-persistence"]


def _text(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit and value.strip()
            and "\x00" not in value)


def _which(name):
    # Windows' which() may also search the current directory. Inspect only
    # explicit absolute PATH entries and never dispatch through a shell shim.
    cwd = Path.cwd().resolve()
    for folder in map(Path, os.get_exec_path()):
        if not folder.is_absolute() or folder.resolve() == cwd:
            continue
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _known_command(name):
    if os.name != "nt":
        binary = _which(name)
        return [binary] if binary else []
    binary = _which(name + ".exe")
    if binary:
        return [binary]
    shim, node = _which(name + ".cmd"), _which("node.exe")
    if shim and node:
        entry = {"codex": "@openai/codex/bin/codex.js", "gemini": "@google/gemini-cli/dist/index.js",
                 "claude": "@anthropic-ai/claude-code/cli.js"}[name]
        script = Path(shim).parent / "node_modules" / entry
        if script.is_file():
            return [node, str(script)]
    return []


def _custom(data_dir):
    path = Path(data_dir) / CONFIG
    try:
        info = path.lstat()
    except FileNotFoundError:
        return []
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(INVALID_CONFIG)
    if os.name != "nt" and any(st.st_uid != os.getuid() or st.st_mode & 0o022
                               for st in (info, path.parent.stat())):
        raise ValueError(INVALID_CONFIG)
    try:
        with path.open("rb") as file:
            raw = file.read(65537)
        if len(raw) > 65536:
            raise ValueError
        config = json.loads(raw.decode("utf-8-sig"))
        if (not isinstance(config, dict) or config.keys() != {"runners"}
                or not isinstance(config["runners"], list) or len(config["runners"]) > 32):
            raise ValueError
        seen = {"codex", "claude", "gemini"}
        for row in config["runners"]:
            required = {"id", "label", "executable"}
            if (not isinstance(row, dict) or not required <= row.keys()
                    or row.keys() - required - {"args", "mode_id"}):
                raise ValueError
            if (not isinstance(row["id"], str) or not ID.fullmatch(row["id"])
                    or row["id"] in seen or not _text(row["label"], 80)):
                raise ValueError
            if not _text(row["executable"], 2048):
                raise ValueError
            exe = Path(row["executable"])
            if not exe.is_absolute() or (os.name == "nt" and
                                         (exe.suffix.lower() != ".exe" or exe.drive.startswith("\\\\"))):
                raise ValueError
            args = row.get("args", [])
            if not isinstance(args, list) or len(args) > 32 or any(
                    not isinstance(arg, str) or len(arg) > 2048 or "\x00" in arg for arg in args):
                raise ValueError
            if "mode_id" in row and not _text(row["mode_id"], 128):
                raise ValueError
            for value in (row["label"], str(exe), row.get("mode_id", ""), *args):
                value.encode("utf-8")
            seen.add(row["id"])
        return config["runners"]
    except (UnicodeError, ValueError, RecursionError, OSError):
        raise ValueError(INVALID_CONFIG) from None


def _catalog(data_dir):
    entries = {
        "codex": ("Codex CLI", "같은 OS 계정에서 codex login status를 확인하세요.", _known_command("codex"), None),
        "claude": ("Claude Code", "같은 OS 계정에서 claude auth status를 확인하세요.", _known_command("claude"), None),
        "gemini": ("Gemini CLI", "Gemini CLI에서 Google 계정에 로그인하세요. ACP와 plan 모드가 필요합니다.",
                   _known_command("gemini"), "plan"),
    }
    for row in _custom(data_dir):
        exe = Path(row["executable"])
        command = [str(exe), *row.get("args", [])] if exe.is_file() and os.access(exe, os.X_OK) else []
        entries[row["id"]] = (row["label"], "로컬 허용 목록에 등록된 ACP 실행기입니다. 해당 CLI에서 로그인하세요.",
                              command, row.get("mode_id"))
    return entries


def runners(data_dir):
    """Public discovery. Does not launch an executable or assert authentication."""
    return [{"id": key, "label": label, "installed": bool(command), "help": help_text}
            for key, (label, help_text, command, _) in _catalog(data_dir).items()]


def _select(runner, data_dir):
    if not isinstance(runner, str) or not ID.fullmatch(runner):
        raise ValueError("목록에서 구독 CLI를 선택하세요.")
    entry = _catalog(data_dir).get(runner)
    if not entry or not entry[2]:
        raise ValueError("로컬에서 사용할 수 있는 구독 CLI를 선택하세요.")
    return entry


def validate(runner, data_dir):
    _select(runner, data_dir)


def _answer(text):
    if not _text(text, MAX_RESULT):
        raise RuntimeError(INVALID_REPLY)
    text.encode("utf-8")
    return text.strip()


def _config_mode(state):
    return next((item for item in state.get("configOptions", []) if item.get("category") == "mode"), None)


async def _set_mode(request, session, state, selected):
    option = _config_mode(state)
    legacy = state.get("modes")
    if option:
        current = option["currentValue"]
        choices = {item["value"] for group in option["options"] for item in group.get("options", [group])}
    elif legacy:
        current = legacy["currentModeId"]
        choices = {item["id"] for item in legacy["availableModes"]}
    elif selected is None:
        return None  # Locally allowlisted, permanently restricted ACP executable.
    else:
        raise RuntimeError(INVALID_MODE)

    if selected is None:
        if current not in ("read-only", "readonly", "plan"):
            raise RuntimeError(INVALID_MODE)
        return current
    if selected not in choices:
        raise RuntimeError(INVALID_MODE)
    if selected != current:
        if option:
            state = await request(3, "session/set_config_option", {
                "sessionId": session, "configId": option["id"], "value": selected})
            if (_config_mode(state) or {}).get("currentValue") != selected:
                raise RuntimeError(INVALID_MODE)
        else:
            await request(3, "session/set_mode", {"sessionId": session, "modeId": selected})
    return selected


async def _acp(proc, cwd, question, mode):
    session = None
    chunks = []
    received = chars = 0

    async def send(message):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        await proc.stdin.drain()

    async def request(seq, method, params):
        nonlocal received, chars
        await send({"id": seq, "method": method, "params": params})
        while True:
            line = await proc.stdout.readline()
            received += len(line)
            if not line or received > MAX_TRAFFIC:
                raise RuntimeError(INVALID_REPLY)
            msg = json.loads(line.decode("utf-8"))
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise RuntimeError(INVALID_REPLY)
            if "method" not in msg:
                if type(msg.get("id")) is not int or msg["id"] != seq:
                    raise RuntimeError(INVALID_REPLY)
                if "error" in msg:
                    raise RuntimeError("ACP 요청이 거절되었습니다. CLI 로그인 상태, 버전과 실행 모드를 확인하세요.")
                if not isinstance(msg.get("result"), dict):
                    raise RuntimeError(INVALID_REPLY)
                return msg["result"]
            if "id" in msg:
                response = ({"result": {"outcome": {"outcome": "cancelled"}}}
                            if msg["method"] == "session/request_permission" else
                            {"error": {"code": -32601, "message": "Client method unavailable"}})
                await send({"id": msg["id"], **response})
            elif method == "session/prompt" and msg["method"] == "session/update":
                event = msg.get("params", {})
                if event.get("sessionId") != session:
                    continue
                update = event["update"]
                kind = update.get("sessionUpdate")
                if kind == "current_mode_update" and update["currentModeId"] != mode:
                    raise RuntimeError(INVALID_MODE)
                if kind == "config_option_update":
                    changed = _config_mode(update)
                    if changed and changed.get("currentValue") != mode:
                        raise RuntimeError(INVALID_MODE)
                if kind == "agent_message_chunk":
                    content = update["content"]
                    if content.get("type") == "text":
                        part = content["text"]
                        if not isinstance(part, str):
                            raise RuntimeError(INVALID_REPLY)
                        chars += len(part)
                        if chars > MAX_RESULT:
                            raise RuntimeError(INVALID_REPLY)
                        chunks.append(part)

    hello = await request(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
    if type(hello.get("protocolVersion")) is not int or hello["protocolVersion"] != 1:
        raise RuntimeError("ACP v1 stdio 실행기가 필요합니다.")
    opened = await request(2, "session/new", {"cwd": str(cwd), "mcpServers": []})
    session = opened.get("sessionId")
    if not _text(session, 512):
        raise RuntimeError(INVALID_REPLY)
    mode = await _set_mode(request, session, opened, mode)
    result = await request(4, "session/prompt", {"sessionId": session,
                           "prompt": [{"type": "text", "text": "봇집 사용자 질문\n" + question}]})
    if result.get("stopReason") != "end_turn":
        raise RuntimeError(INVALID_REPLY)
    return _answer("".join(chunks))


async def _claude(proc, question):
    proc.stdin.write(question.encode("utf-8"))
    await proc.stdin.drain()
    proc.stdin.close()
    raw = bytearray()
    while chunk := await proc.stdout.read(8192):
        raw.extend(chunk)
        if len(raw) > MAX_LINE:
            raise RuntimeError(INVALID_REPLY)
    if await proc.wait():
        raise RuntimeError("Claude Code 실행에 실패했습니다. 로그인 상태와 지원 옵션을 확인하세요.")
    event = json.loads(raw.decode("utf-8"))
    if event.get("type") != "result" or event.get("subtype") != "success" or event.get("is_error") is not False:
        raise RuntimeError(INVALID_REPLY)
    return _answer(event.get("result"))


async def _run(command, cwd, runner, question, mode):
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
               else {"start_new_session": True})
    # Preserve the OS login's home and keyring. Browser requests and unrelated
    # service keys never become runner environment variables.
    env_keys = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
                "SYSTEMROOT", "WINDIR", "USERPROFILE", "USERNAME", "HOMEDRIVE", "HOMEPATH",
                "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
                "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "DBUS_SESSION_BUS_ADDRESS",
                "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
                "XDG_RUNTIME_DIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE",
                "NODE_EXTRA_CA_CERTS", "CLAUDE_CONFIG_DIR", "GOOGLE_CLOUD_PROJECT",
                "GOOGLE_CLOUD_PROJECT_ID", "GEMINI_CLI_HOME", "GEMINI_CLI_SYSTEM_SETTINGS_PATH",
                "GEMINI_CLI_SYSTEM_DEFAULTS_PATH", "CODEX_HOME"}
    env = {k: v for k, v in os.environ.items() if k.upper() in env_keys}
    env["NO_BROWSER"] = "true"
    proc = await asyncio.create_subprocess_exec(*command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                limit=MAX_LINE, **options)
    try:
        exchange = _claude(proc, question) if runner == "claude" else _acp(proc, cwd, question, mode)
        result = await asyncio.wait_for(exchange, TIMEOUT)
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 0.4)
        except asyncio.TimeoutError:
            pass
        if proc.returncode not in (0, None):
            raise RuntimeError(INVALID_REPLY)
        return result
    finally:
        if os.name == "nt":
            if proc.returncode is None:
                try:
                    subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                                    "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        proc.stdin.close()
        # Drain already buffered output after killing the child so wait() also
        # finishes when asyncio paused a full pipe during an oversized response.
        async def discard():
            while await proc.stdout.read(8192):
                pass
            await proc.wait()

        try:
            await asyncio.wait_for(discard(), 2)
        except (OSError, asyncio.TimeoutError):
            pass


def _gemini_args(cwd):
    settings = cwd / ".gemini"
    settings.mkdir()
    (settings / "settings.json").write_text(json.dumps({
        "tools": {"core": [], "discoveryCommand": "", "callCommand": ""},
        "hooksConfig": {"enabled": False}, "mcp": {"allowed": []},
        "admin": {"mcp": {"enabled": False}, "extensions": {"enabled": False},
                  "skills": {"enabled": False}},
        "advanced": {"ignoreLocalEnv": True},
    }), encoding="utf-8")
    policy = settings / "botzip.toml"
    policy.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n', encoding="utf-8")
    return ["--acp", "--skip-trust", "--approval-mode", "plan", "--extensions", "none",
            "--admin-policy", str(policy), "--policy", str(policy)]


def call(runner, question, project_path, data_dir):
    """Use the local account's CLI for one turn. Discard diagnostics and status messages."""
    _, _, command, mode = _select(runner, data_dir)
    if not _text(question, 96000):
        raise ValueError("구독 CLI 질문의 크기와 형식을 확인하세요.")
    question.encode("utf-8")
    if runner == "codex":
        from hub import ask_codex
        return _answer(ask_codex(command, Path(project_path), question))
    try:
        # A browser-selected project may contain CLI hooks, servers, or dotenv
        # files. Other runners receive the room's supplied context in the prompt.
        with tempfile.TemporaryDirectory(prefix="botzip-run-") as tmp:
            cwd = Path(tmp).resolve()
            if runner == "claude":
                command = [*command, *CLAUDE_ARGS]
            elif runner == "gemini":
                command = [*command, *_gemini_args(cwd)]
            return asyncio.run(_run(command, cwd, runner, question, mode))
    except (TimeoutError, asyncio.TimeoutError):
        raise RuntimeError("구독 CLI가 제한 시간 안에 응답하지 않았습니다.") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise RuntimeError("CLI 응답을 읽을 수 없습니다. 설치, 로그인과 버전을 확인하세요.") from None
