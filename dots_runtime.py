"""Run the Botzip-managed dots connector and OAuth/MCP bridge on loopback."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


BRIDGE_PORT = 8767
CONNECTOR_PORT = 8766
RELEASE = "46010a7bd840ae673cccf432d321e53732243152"
PACKAGE = f"dots-bridge @ https://codeload.github.com/uezo/dots-bridge/zip/{RELEASE}"
CONNECTOR = f"http://127.0.0.1:{CONNECTOR_PORT}/v1"
# Closing the hub's pipe also stops the sidecar if the hub is terminated.
BOOT = (
    "import os, sys, threading; "
    "from dots_bridge.cli import main; "
    "threading.Thread(target=lambda: (sys.stdin.buffer.read(1), os._exit(0)), daemon=True).start(); "
    "raise SystemExit(main())"
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _https(value, *, callback=False):
    try:
        if (not isinstance(value, str) or not value or len(value) > 2048
                or not value.isascii() or any(ord(c) <= 32 or c in '\\\"' for c in value)):
            raise ValueError
        parsed = urlsplit(value)
        host = parsed.hostname or ""
        if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
                or parsed.fragment or not host or parsed.port == 0):
            raise ValueError
        if callback:
            if not (host in ("chatgpt.com", "openai.com")
                    or host.endswith((".chatgpt.com", ".openai.com"))):
                raise ValueError
            return value
        if (parsed.path not in ("", "/") or parsed.query or "." not in host
                or not host.rsplit(".",1)[1].isalpha()):
            raise ValueError
        return value.rstrip("/")
    except ValueError:
        if callback:
            raise ValueError("ChatGPT에 표시된 HTTPS OAuth 콜백 주소를 입력하세요.") from None
        raise ValueError("dots 브리지의 공개 HTTPS 기본 주소를 입력하세요. /mcp 경로는 제외하세요.") from None


class DotsRuntime:
    label = "dots (내장)"

    def __init__(self, data_dir):
        self.root = data_dir.resolve() / "dots"
        self.config = self.root / "bridge.toml"
        self.install_stamp = self.root / RELEASE
        folder = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        self.python = self.root / "venv" / folder
        self.processes = []
        self.lock = threading.RLock()

    def _settings(self):
        if not self.config.exists():
            return {}
        if sys.version_info < (3, 11):
            raise RuntimeError("내장 dots 브리지에는 Python 3.11 이상이 필요합니다.")
        import tomllib
        try:
            return tomllib.loads(self.config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError("내장 dots 설정 파일을 읽을 수 없습니다.") from None

    def running(self):
        return len(self.processes) == 2 and all(p.poll() is None for p in self.processes)

    def status(self):
        with self.lock:
            settings = self._settings()
            return {"running": self.running(), "bridge_port": BRIDGE_PORT,
                    "public_url": settings.get("public_base_url", ""),
                    "redirect_uri": settings.get("redirect_uri", "")}

    def _install(self):
        if self.install_stamp.is_file() and self.python.is_file():
            return
        try:
            import venv
        except ImportError:
            raise RuntimeError("dots 설치에는 venv가 필요합니다. 일반 Python 3.11 이상으로 봇집 소스 버전을 실행하세요.") from None
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            if not self.python.is_file():
                venv.create(self.root / "venv", with_pip=True)
            subprocess.run([str(self.python), "-I", "-m", "pip", "--disable-pip-version-check", "install",
                            "--no-input", PACKAGE], cwd=self.root, timeout=240, check=True,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError("dots 브리지 설치를 마치지 못했습니다. 네트워크 연결을 확인하고 다시 시도하세요.") from None
        self.install_stamp.touch()

    def _write_settings(self, settings):
        content = "".join(f"{k} = {json.dumps(v)}\n" for k, v in settings.items())
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as outfile:
            outfile.write(content)
        try:
            os.replace(outfile.name, self.config)
        finally:
            if os.path.exists(outfile.name):
                os.unlink(outfile.name)

    def configure(self, public_url, redirect_uri):
        public_url = _https(public_url)
        redirect_uri = _https(redirect_uri, callback=True) if redirect_uri != "" else ""
        if sys.version_info < (3, 11):
            raise ValueError("내장 dots 브리지에는 Python 3.11 이상이 필요합니다.")
        with self.lock:
            settings = self._settings()
            if not settings:
                settings = {"owner_key": secrets.token_urlsafe(32), "api_key": secrets.token_urlsafe(32),
                            "storage_key": secrets.token_urlsafe(32) + "=", "port": BRIDGE_PORT}
            updated = {**settings, "public_base_url": public_url, "redirect_uri": redirect_uri}
            self._install()
            if updated != settings:
                self.stop()
                self._write_settings(updated)
            self.start()
            return {**self.status(), "owner_key": updated["owner_key"]}

    def _get(self, port, path, api_key):
        opener = build_opener(ProxyHandler({}), NoRedirect())
        request = Request(f"http://127.0.0.1:{port}" + path, headers={"Authorization": "Bearer " + api_key})
        with opener.open(request, timeout=1) as response:
            return json.loads(response.read(65536))

    def start(self):
        with self.lock:
            settings = self._settings()
            if not settings or not self.install_stamp.is_file() or self.running():
                return
            self.stop()
            for port in (BRIDGE_PORT, CONNECTOR_PORT):
                with socket.socket() as sock:
                    try:
                        sock.bind(("127.0.0.1", port))
                    except OSError:
                        raise RuntimeError(f"내장 dots 브리지에 필요한 {port}번 포트가 이미 사용 중입니다.") from None
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("DOTS_BRIDGE_")}
            try:
                for args in (["serve"], ["connector", "openai", "--port", str(CONNECTOR_PORT)]):
                    command = [str(self.python), "-I", "-c", BOOT, "--config", str(self.config), *args]
                    self.processes.append(subprocess.Popen(command, cwd=self.root, env=env, stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))
                deadline = time.monotonic() + 15
                while self.running() and time.monotonic() < deadline:
                    try:
                        self._get(BRIDGE_PORT, "/api/subscriptions", settings["api_key"])
                        self._get(CONNECTOR_PORT, "/v1/models", settings["api_key"])
                        return
                    except (OSError, ValueError):
                        time.sleep(0.2)
            except OSError:
                pass
            self.stop()
            raise RuntimeError("내장 dots 브리지를 시작할 수 없습니다.")

    def stop(self):
        with self.lock:
            for process in self.processes:
                process.stdin.close()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            self.processes.clear()

    def connection(self):
        with self.lock:
            if not self.running():
                raise ValueError("내장 dots 브리지를 먼저 실행하세요.")
            api_key = self._settings()["api_key"]
            try:
                subscriptions = self._get(BRIDGE_PORT, "/api/subscriptions", api_key)["subscriptions"]
            except (OSError, ValueError, KeyError):
                raise RuntimeError("dots 이벤트 구독 상태를 확인할 수 없습니다.") from None
            if not any(s.get("channel") == "default" for s in subscriptions):
                raise ValueError("ChatGPT의 Dot 채팅에서 default 채널 이벤트 구독을 먼저 완료하세요.")
            return {"kind": "openai", "url": CONNECTOR + "/chat/completions",
                    "model": "dots", "timeout_seconds": 660}, api_key
