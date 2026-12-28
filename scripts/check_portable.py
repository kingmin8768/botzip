"""Exercise a trusted release archive on its target OS. Uses local ports only."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from uuid import uuid4
import zipfile


@contextmanager
def launch(folder, example=False):
    # Keep paths and arguments relative to the launcher's directory, not the caller's.
    if os.name == "nt":
        command = [os.environ["COMSPEC"], "/d", "/c",
                   r"botzip\examples\word_count.cmd" if example else r"botzip\start.cmd"]
    elif sys.platform == "darwin":
        command = ["botzip/examples/word_count.command" if example else "botzip/start.command"]
    else:
        command = ["botzip/start.sh", "--word-count"] if example else ["botzip/start.sh"]
    if not example:
        command += ["--no-open", "--project", "../독서 모임", "--data-dir", "../저장 공간"]
    # A fallback to a Python on PATH must fail this check.
    env = dict(os.environ, HOME=str(folder), USERPROFILE=str(folder), PYTHONHOME=str(folder / "absent"),
               PATH=str(Path(os.environ["SystemRoot"]) / "System32") if os.name == "nt" else "/usr/bin:/bin")
    with subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, encoding="utf-8", errors="replace") as process:
        try:
            line = process.stdout.readline()
            address = re.search(r"http://127\.0\.0\.1:\d+", line)
            assert line.startswith("Botzip ") and address, line
            yield address.group()
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    # Only the cmd.exe we started and the bundled interpreter it launched.
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, check=True)
                else:
                    process.terminate()
                process.wait(timeout=10)


def api(url, route, **payload):
    data = json.dumps({"room": 1, **payload}).encode() if payload else None
    req = Request(url + "/api/" + route, data, {"Content-Type": "application/json", "X-Botzip": "1"})
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def send(url, **payload):
    turn = api(url, "messages", token=str(uuid4()), **payload)["id"]
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        latest = api(url, "room?room=1")["turns"][-1]
        if latest["id"] == turn and latest["status"] == "done":
            return latest
        if latest["status"] == "error":
            raise AssertionError(latest)
        time.sleep(0.05)
    raise TimeoutError("No reply from the local bot")


def check(archive):
    with tempfile.TemporaryDirectory(prefix="봇집 test ") as temp:
        folder = Path(temp)
        if os.name == "nt":
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(folder)
            python = folder / "botzip/runtime/python.exe"
        else:
            subprocess.run(["tar", "-xzf", str(archive), "-C", temp], check=True)
            python = folder / "botzip/runtime/bin/python3"
            assert (folder / "botzip/runtime/licenses/LICENSE.openssl-3.txt").is_file()
        probe = "import platform,sqlite3,ssl; print(platform.machine())"
        machine = subprocess.check_output([python, "-I", "-B", "-c", probe], text=True).strip().lower()
        assert machine == platform.machine().lower(), machine
        assert ("arm64" in archive.name) == (machine in ("arm64", "aarch64")), machine
        if os.environ.get("BOTZIP_TEST_NATIVE_VAULT") == "1":
            subprocess.run([python, "-B", "-X", "utf8", "-m", "unittest",
                            "tests.test_credential_vault.VaultTest.test_real_native_vault_survives_separate_python_process"],
                           cwd=folder / "botzip", check=True)
        (folder / "독서 모임" / "책 42").mkdir(parents=True)
        with launch(folder, example=True) as endpoint:
            with launch(folder) as url:
                with urlopen(url, timeout=10) as response:
                    assert b'id="try-compare"' in response.read()
                assert "책 42" in send(url, body="@폴더봇 목록")["reply"]
                # Exercise Windows DPAPI with a disposable value in the temporary workspace.
                secret = secrets.token_urlsafe(32) if os.name == "nt" else None
                bot = api(url, "connections/connect", label="예제", secret=secret,
                          spec={"kind": "http", "url": endpoint + "/ask"})
                api(url, "connections/bot", connection=bot["id"], name="글자봇", role="글자 수")
                result = send(url, body="봇집 첫 연결", compare=["글자봇", "글자 통계"])
                assert [task["result"] for task in result["tasks"]] == [
                    "공백 포함 7자 · 3어절", "공백 포함 7자 · 3어절 · 1줄"]
            with launch(folder) as reopened:
                assert reopened == url
                assert api(reopened, "room?room=1")["turns"][-1] == result
                assert api(reopened, "connections?room=1")["connections"][0]["label"] == "예제"
                assert send(reopened, body="@글자봇 다시 연결")["reply"] == "공백 포함 5자 · 2어절"
        print(f"{archive.name} · {machine} · launch, folders, HTTP bot, comparison and restart passed")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
