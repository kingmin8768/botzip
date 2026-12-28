"""Botzip's SSH adapter and single-request device worker."""

import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading


MAX_BYTES = 128 * 1024
SSH_TIMEOUT = 130  # Includes the remote read-only Codex helper's 120 seconds.
ACTIONS = ("folders", "codex")
ALIAS = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
# This literal works in cmd, PowerShell and POSIX login shells. No request
# field or SSH config value is interpolated into Python or shell source.
WORKER = """ -I -c "from pathlib import Path; import runpy; runpy.run_path(str(Path.home()/'.botzip'/'worker'/'devices.py'),run_name='__main__')" worker"""
COMMAND = {"macos": "python3" + WORKER, "linux": "python3" + WORKER, "windows": "python" + WORKER}
ERRORS = {
    "request": "기기 요청 형식 또는 크기를 확인하세요.",
    "denied": "이 기기에서 허용한 프로젝트와 작업을 확인하세요.",
    "config": "기기의 projects.json 경로, 권한, 설정을 확인하세요.",
    "project": "기기에서 허용한 프로젝트 폴더를 열 수 없습니다.",
    "codex": "기기의 Codex 실행에 실패했습니다. 설치, 로그인 상태와 실행 시간을 확인하세요.",
    "size": "기기 응답의 UTF-8 크기 제한을 초과했습니다.",
    "worker": "기기 워커 설치와 파일 접근 권한을 확인하세요.",
}
SSH_ERROR = "SSH 기기 호출에 실패했습니다. 별칭, 등록된 호스트 키, 인증 키와 워커 설치를 확인하세요."


def _alias(value):
    return isinstance(value, str) and ALIAS.fullmatch(value)


def validate_device(spec):
    fields = {"name", "role", "kind", "host", "project", "action"}
    if (not isinstance(spec, dict) or set(spec) - {"platform"} != fields
            or spec["kind"] != "device" or not _alias(spec["host"]) or not _alias(spec["project"])
            or spec["action"] not in ACTIONS or not isinstance(spec.get("platform", "macos"), str)
            or spec.get("platform", "macos") not in COMMAND):
        raise ValueError("기기 설정의 필드, SSH 별칭, 프로젝트, 작업과 플랫폼을 확인하세요.")
    if (not isinstance(spec["name"], str) or not re.fullmatch(r"[\w-]{1,32}", spec["name"])
            or not isinstance(spec["role"], str) or not spec["role"].strip()
            or "\x00" in spec["role"] or len(spec["role"]) > 500):
        raise ValueError("기기 이름과 역할을 확인하세요.")
    spec["role"].encode("utf-8")  # UnicodeEncodeError is a ValueError.


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _ssh_args(spec):
    ssh = (str(Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe")
           if os.name == "nt" else "/usr/bin/ssh")
    options = ("BatchMode=yes", "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
               "VerifyHostKeyDNS=no", "KnownHostsCommand=none", "NoHostAuthenticationForLocalhost=no",
               "PreferredAuthentications=publickey", "IdentitiesOnly=yes",
               "ClearAllForwardings=yes", "PermitLocalCommand=no", "ControlPath=none",
               "Tunnel=no")
    args = [ssh, "-T", "-a", "-x"]
    for option in options:
        args.extend(("-o", option))
    return [*args, "--", spec["host"], COMMAND[spec.get("platform", "macos")]]


def _exchange(args, data):
    # Bound both the transfer and the wait for exit with one deadline. Never
    # collect diagnostics from SSH (which can contain local paths or banners).
    expired = threading.Event()
    try:
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            def expire():
                expired.set()
                proc.kill()

            timer = threading.Timer(SSH_TIMEOUT, expire)
            timer.start()
            try:
                proc.stdin.write(data)
                proc.stdin.close()
                response = proc.stdout.read(MAX_BYTES + 1)
                if len(response) > MAX_BYTES:
                    raise RuntimeError(ERRORS["size"])
                if proc.wait():
                    raise RuntimeError(SSH_ERROR)
                return response
            finally:
                timer.cancel()
                timer.join()
                if proc.poll() is None:
                    proc.kill()
                if expired.is_set():
                    raise RuntimeError("SSH 기기 요청 시간이 초과되었습니다.") from None
    except OSError:
        raise RuntimeError(SSH_ERROR) from None


def call_device(spec, instruction, context):
    validate_device(spec)
    request = {"project": spec["project"], "action": spec["action"]}
    if request["action"] == "codex":
        request.update(instruction=instruction, context=context)
        if not _valid_request(request):
            raise ValueError(ERRORS["request"])
    try:
        data = _encode(request)
    except UnicodeError:
        raise ValueError(ERRORS["request"]) from None
    if len(data) > MAX_BYTES:
        raise ValueError(ERRORS["request"])
    data = _exchange(_ssh_args(spec), data)
    try:
        response = json.loads(data.decode("utf-8"))
        if isinstance(response, dict):
            reply = response.get("reply")
            if response.keys() == {"reply"} and isinstance(reply, str) and reply.strip() and "\0" not in reply:
                reply.encode("utf-8")
                return reply
            if response.keys() == {"error"} and isinstance(response["error"], str) and response["error"] in ERRORS:
                raise RuntimeError(ERRORS[response["error"]])
    except (ValueError, RecursionError):
        pass
    raise RuntimeError("기기에서 올바른 UTF-8 JSON 응답을 받지 못했습니다.")


def _valid_request(request):
    if not isinstance(request, dict) or not _alias(request.get("project")):
        return False
    if request.get("action") == "folders":
        return request.keys() == {"project", "action"}
    return (request.get("action") == "codex"
            and request.keys() == {"project", "action", "instruction", "context"}
            and all(isinstance(request[k], str) and len(request[k]) <= MAX_BYTES
                    and "\0" not in request[k] for k in ("instruction", "context"))
            and bool(request["instruction"].strip()))


class WorkerError(Exception):
    """A protocol error code safe to return to the sender."""


def _allowed_project(alias, action):
    config = Path.home() / ".botzip/worker/projects.json"
    try:
        if os.name != "nt":
            for path in (config.parent.parent, config.parent, config):
                info = path.lstat()
                if (info.st_uid != os.getuid() or info.st_mode & 0o022
                        or stat.S_ISLNK(info.st_mode)):
                    raise WorkerError("config")
            if info.st_mode & 0o077:
                raise WorkerError("config")
        if config.is_symlink() or not config.is_file():
            raise WorkerError("config")
        with config.open("rb") as file:
            data = file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise WorkerError("config")
        projects = json.loads(data.decode("utf-8-sig"))
        if not isinstance(projects, dict):
            raise WorkerError("config")
    except (OSError, ValueError, RecursionError):
        raise WorkerError("config") from None
    if alias not in projects:
        raise WorkerError("denied")
    entry = projects[alias]
    if (not isinstance(entry, dict) or entry.keys() != {"path", "actions"}
            or not isinstance(entry["path"], str) or not isinstance(entry["actions"], list)
            or any(a not in ACTIONS for a in entry["actions"])):
        raise WorkerError("config")
    if action not in entry["actions"]:
        raise WorkerError("denied")
    path = Path(entry["path"])
    if not path.is_absolute() or (os.name == "nt" and path.drive.startswith("\\\\")):
        raise WorkerError("config")
    try:
        if path.resolve(strict=True) != path or not path.is_dir():
            raise WorkerError("project")
    except (OSError, ValueError, RuntimeError):
        raise WorkerError("project") from None
    return path


def _reply(request):
    if not _valid_request(request):
        raise WorkerError("request")
    try:
        _encode(request)  # Reject escaped lone surrogates too.
    except UnicodeError:
        raise WorkerError("request") from None
    project = _allowed_project(request["project"], request["action"])
    from hub import ask_codex, codex_command, folder_listing
    if request["action"] == "folders":
        listing = folder_listing(project)
        if not listing["count"]:
            return "프로젝트에 표시할 최상위 폴더가 없습니다."
        lines = [f"최상위 폴더 {listing['count']}개", *listing["names"]]
        if listing["count"] > len(listing["names"]):
            lines.append(f"처음 {len(listing['names'])}개만 표시합니다.")
        return "\n".join(lines)
    prompt = request["instruction"]
    if request["context"]:
        prompt = f"참고용 방 문맥\n{request['context']}\n\n사용자의 요청\n{prompt}"
    try:
        return ask_codex(codex_command(), project, prompt)
    except (RuntimeError, OSError, ValueError):
        raise WorkerError("codex") from None


def worker():
    try:
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise WorkerError("request")
        try:
            request = json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError):
            raise WorkerError("request") from None
        result = _encode({"reply": _reply(request)})
        if len(result) > MAX_BYTES:
            raise WorkerError("size")
    except WorkerError as error:
        result = _encode({"error": error.args[0]})
    except (ImportError, OSError, ValueError):
        result = _encode({"error": "worker"})
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="봇집의 기기 요청 한 건을 표준 입력에서 읽습니다.")
    parser.add_argument("command", choices=("worker",))
    parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    worker()
