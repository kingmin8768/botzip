import io
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import urlopen
import zipfile

import device_setup
import devices
from hub import Handler, Room


class DeviceSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / "작업 폴더"
        self.project.mkdir()
        self.worker = self.home / ".botzip/worker"
        self.config = self.worker / "projects.json"
        self.package = self.home / "download"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))

    def extract(self, data=None):
        with zipfile.ZipFile(io.BytesIO(data or device_setup.bundle())) as archive:
            archive.extractall(self.package)

    def install(self, alias="work", actions="folders", confirm="yes", success=True):
        answers = [str(self.project), alias, actions]
        if confirm is not None:
            answers.append(confirm)
        run = subprocess.run([sys.executable, "-X", "utf8", "-I", self.package / "setup.py"],
                             input="\n".join(answers) + "\n", encoding="utf-8", capture_output=True,
                             env=self.env, cwd=self.home, timeout=40)
        self.assertEqual(run.returncode == 0, success, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def request(self, request):
        platform = "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"
        command = [sys.executable, *shlex.split(devices.COMMAND[platform])[1:]]
        run = subprocess.run(command, input=json.dumps(request).encode(), env=self.env,
                             cwd=self.home, check=True, capture_output=True, timeout=10)
        return json.loads(run.stdout.decode())

    def test_ui_download_installs_current_sources_and_runs_worker(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.room = Room(self.project, self.home / "test.sqlite3")
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                with urlopen(base + "/connect?room=1", timeout=5) as response:
                    link = re.search(r'href="([^"]+\.zip)"', response.read().decode()).group(1)
                with urlopen(base + link, timeout=5) as response:
                    self.assertEqual(response.headers.get_content_type(), "application/zip")
                    data = response.read()
            finally:
                server.shutdown()
                thread.join()
        names = {"hub.py", "team.py", "knowledge.py", "workspace.py", "devices.py", "device_setup.py",
                 "subscription.py", "connections.py", "bridge.py", "outbound_mcp.py", "outbound_http.py",
                 "credential_vault.py"}
        root = Path(device_setup.__file__).parent
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(set(archive.namelist()), names | {"setup.py", "README.md", "docs/devices.md"})
            for name in names | {"docs/devices.md"}:
                self.assertEqual(archive.read(name), (root / name).read_bytes())
        self.extract(data)
        self.install()
        (self.project / "현장 자료").mkdir()
        self.assertEqual(self.request({"project": "work", "action": "folders"}),
                         {"reply": "최상위 폴더 1개\n현장 자료"})
        self.assertEqual(self.request({"project": "other", "action": "folders"}), {"error": "denied"})
        self.assertEqual(self.request({"project": "work", "action": "codex", "context": "",
                                       "instruction": "확인"}), {"error": "denied"})
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.config.stat().st_mode), 0o600)
        else:
            ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            script = ("$s = (Get-Item -LiteralPath $env:BOTZIP_TEST_CONFIG).GetAccessControl();"
                      "$current = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value;"
                      "$s.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) | "
                      "ForEach-Object { if ($_.AccessControlType -eq 'Allow' -and "
                      "$_.IdentityReference.Value -ne $current)"
                      "{exit 1} }; if ($s.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $current){exit 1}")
            subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                           env={**self.env, "BOTZIP_TEST_CONFIG": str(self.config)}, timeout=10)

    def test_repeat_merge_and_confirm_only_selected_alias(self):
        self.extract()
        ssh_keys = self.home / ".ssh/authorized_keys"
        ssh_keys.parent.mkdir()
        ssh_keys.write_bytes(b"keep existing keys\n")
        self.install()
        original = self.config.stat().st_mtime_ns
        self.install(confirm=None)
        self.assertEqual(self.config.stat().st_mtime_ns, original)
        self.install(alias="other", actions="codex")
        before = self.config.read_bytes()
        self.install(actions="folders,codex", confirm="no")
        self.assertEqual(self.config.read_bytes(), before)
        self.install(actions="folders,codex")
        after = json.loads(self.config.read_bytes())
        self.assertEqual(after, {"work": {"path": str(self.project), "actions": ["folders", "codex"]},
                                 "other": json.loads(before)["other"]})
        self.assertEqual(ssh_keys.read_bytes(), b"keep existing keys\n")

    def test_redirected_install_cannot_write_outside_worker(self):
        unrelated = self.home / "unrelated"
        unrelated.mkdir()
        try:
            (self.home / ".botzip").symlink_to(unrelated, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation unavailable")
        self.extract()
        self.install(success=False)
        self.assertEqual(list(unrelated.iterdir()), [])

    def test_conflict_and_broken_config_preserve_existing_files(self):
        self.extract()
        self.install(confirm="no")
        collision = self.worker / "hub.py"
        collision.write_bytes(b"someone else's file")
        self.install(success=False)
        self.assertEqual(collision.read_bytes(), b"someone else's file")
        self.assertFalse(self.config.exists())
        self.assertFalse((self.worker / "devices.py").exists())
        collision.unlink()
        bad = b'{"work":{},"work":{}}'
        self.config.write_bytes(bad)
        self.config.chmod(0o600)
        self.install(success=False)
        self.assertEqual(self.config.read_bytes(), bad)

    def test_shared_allowlist_is_never_adopted(self):
        self.extract()
        self.install()
        if os.name == "nt":
            icacls = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
            subprocess.run([str(icacls), str(self.config), "/grant", "*S-1-1-0:R"],
                           capture_output=True, check=True, timeout=5)
        else:
            self.config.chmod(0o644)
        before = self.config.read_bytes()
        self.install(alias="new", success=False)
        self.assertEqual(self.config.read_bytes(), before)

    def test_alias_discovery_reads_only_explicit_host_arguments(self):
        with patch.object(Path, "home", return_value=self.home), patch("subprocess.Popen") as spawn:
            self.assertEqual(device_setup.ssh_aliases(), [])
            ssh = self.home / ".ssh"
            ssh.mkdir()
            (ssh / "more").write_text("Host included-secret\n")
            (ssh / "config").write_text(
                'hOsT = alpha "test-mac" * !ignored w? rk[0-9] # secret-comment\n'
                'HostName secret-host\n IdentityFile ~/.ssh/secret-key\n'
                'Include more\n Match exec "secret-command"\n'
                'Host ALPHA\nHost -unsafe /absolute\nHost "broken\n', encoding="utf-8")
            self.assertEqual(device_setup.ssh_aliases(), ["alpha", "test-mac"])
            spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
