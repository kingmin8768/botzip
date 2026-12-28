import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import devices


SPEC = {"name": "맥북1", "role": "폴더 조회", "kind": "device", "host": "test-mac",
        "project": "work", "action": "folders"}


class DeviceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.worker = self.home / ".botzip/worker"
        self.worker.mkdir(parents=True)
        for module in Path(devices.__file__).parent.glob("*.py"):
            if not module.name.startswith("test_"):
                shutil.copyfile(module, self.worker / module.name)
        self.project = self.home / "프로젝트 with spaces"
        self.project.mkdir()
        self.config = self.worker / "projects.json"
        self.allow(str(self.project), ["folders"])
        self.env = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        self.command = [sys.executable, *shlex.split(devices.COMMAND["windows"])[1:]]

    def allow(self, path, actions):
        self.config.write_text(json.dumps({"work": {"path": path, "actions": actions}}), encoding="utf-8")
        self.config.chmod(0o600)

    def request(self, data):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        run = subprocess.run(self.command, input=data, capture_output=True, check=True,
                             env={**os.environ, **self.env}, cwd=self.home, timeout=10)
        self.assertEqual(run.stderr, b"")
        return json.loads(run.stdout.decode("utf-8"))

    def test_actual_worker_round_trip(self):
        from team import Team
        for folder in ("한글", "public", ".hidden", "__pycache__"):
            (self.project / folder).mkdir()
        team_config = self.home / "team.local.json"
        team_config.write_text(json.dumps({"specialists": [SPEC]}), encoding="utf-8")

        def ssh_stub(args, data):
            self.assertEqual(json.loads(data), {"project": "work", "action": "folders"})
            self.assertEqual(args[-2:], ["test-mac", devices.COMMAND["macos"]])
            return exchange(self.command, data)
        exchange = devices._exchange
        with patch.dict(os.environ, self.env), patch.object(devices, "_exchange", ssh_stub):
            reply = Team(team_config).direct("맥북1", "질문", "기기로 보내지 않을 방 자료", None, None)
            self.assertEqual(reply, "최상위 폴더 2개\npublic\n한글")

    def test_denies_unknown_alias_action_and_overrides(self):
        base = {"project": "work", "action": "folders"}
        for update, code in [({"project": "other"}, "denied"), ({"project": "../work"}, "request"),
                             ({"action": "shell"}, "request"), ({"cwd": str(self.home)}, "request"),
                             ({"command": "whoami"}, "request"),
                             ({"action": "codex", "instruction": "질문", "context": ""}, "denied")]:
            with self.subTest(update=update):
                self.assertEqual(self.request({**base, **update}), {"error": code})

    def test_private_allowlist_is_required(self):
        base = {"project": "work", "action": "folders"}
        for path, actions, code in [("relative/path", ["folders"], "config"),
                                    (str(self.project), "folders", "config"),
                                    (str(self.project), ["other"], "config"),
                                    (str(self.project), [], "denied"),
                                    (str(self.home / "missing"), ["folders"], "project")]:
            with self.subTest(path=path, actions=actions):
                self.allow(path, actions)
                self.assertEqual(self.request(base), {"error": code})
        self.config.unlink()
        self.assertEqual(self.request(base), {"error": "config"})

    @unittest.skipIf(os.name == "nt", "POSIX mode bits")
    def test_world_readable_config_is_rejected(self):
        self.config.chmod(0o644)
        self.assertEqual(self.request({"project": "work", "action": "folders"}), {"error": "config"})

    def test_rejects_invalid_or_oversized_requests(self):
        for raw in (b"\xff", b"{}", b"x" * (devices.MAX_BYTES + 1),
                    b'{"project":"work","action":"codex","instruction":"\\ud800","context":""}'):
            with self.subTest(length=len(raw)):
                self.assertEqual(self.request(raw), {"error": "request"})
        with patch.object(devices, "_exchange") as ssh:
            for value in ("\ud800", "한" * devices.MAX_BYTES):
                with self.assertRaises(ValueError):
                    devices.call_device({**SPEC, "action": "codex"}, value, "")
            ssh.assert_not_called()

    def test_validates_trusted_config_before_ssh(self):
        devices.validate_device(SPEC)
        with patch.object(devices, "_exchange") as ssh:
            for key, value in [("host", "-oProxyCommand=x"), ("host", "user@host"), ("host", "x\ny"),
                               ("project", "/tmp"), ("project", ".."), ("name", "@맥"), ("name", "나;whoami"),
                               ("role", ""), ("action", "command"), ("platform", None), ("platform", []),
                               ("platform", "linux; echo"), ("kind", "ssh"),
                               ("command", "hostname")]:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    devices.call_device({**SPEC, key: value}, "목록", "")
            ssh.assert_not_called()

    def test_codex_data_stays_on_stdin_and_ssh_command_is_fixed(self):
        question, context = '"; echo $HOME & exit', "방에서 고른 한글 자료"
        for platform in ("macos", "windows", "linux"):
            spec = {**SPEC, "platform": platform, "action": "codex"}
            with self.subTest(platform=platform), patch.object(devices, "_exchange",
                       return_value='{"reply":"정상"}'.encode()) as ssh:
                self.assertEqual(devices.call_device(spec, question, context), "정상")
                args, data = ssh.call_args.args
                self.assertEqual(args[-3:], ["--", SPEC["host"], devices.COMMAND[platform]])
                self.assertTrue(args[-1].startswith("python -I " if platform == "windows" else "python3 -I "))
                for setting in ("-T", "-a", "-x", "BatchMode=yes", "StrictHostKeyChecking=yes",
                                "PreferredAuthentications=publickey", "ClearAllForwardings=yes",
                                "PermitLocalCommand=no", "ControlPath=none", "UpdateHostKeys=no"):
                    self.assertIn(setting, args)
                self.assertNotIn(question, " ".join(args))
                self.assertNotIn(context, " ".join(args))
                self.assertEqual(json.loads(data.decode("utf-8")), {"project": "work", "action": "codex",
                                 "instruction": question, "context": context})

    def test_native_ssh_options_override_permissive_config_offline(self):
        args = devices._ssh_args(SPEC)
        if not Path(args[0]).is_file():
            self.skipTest("OpenSSH client unavailable")
        config = self.home / "ssh_config"
        config.write_text("Host test-mac\n HostName 127.0.0.1\n ForwardAgent yes\n"
                          " ForwardX11 yes\n RequestTTY force\n StrictHostKeyChecking no\n"
                          " NoHostAuthenticationForLocalhost yes\n", encoding="ascii")
        # -G only prints the effective config; -F excludes the user's SSH config.
        run = subprocess.run([args[0], "-G", "-F", str(config), *args[1:]], check=True,
                             capture_output=True, text=True, timeout=10)
        settings = dict(line.split(" ", 1) for line in run.stdout.splitlines() if " " in line)
        for key in ("batchmode", "stricthostkeychecking", "clearallforwardings"):
            self.assertIn(settings[key], ("true", "yes"))
        for key in ("requesttty", "forwardx11", "forwardagent", "nohostauthenticationforlocalhost"):
            self.assertIn(settings[key], ("false", "no"))

    def test_codex_uses_allowed_directory_and_shared_helper(self):
        self.allow(str(self.project), ["codex"])
        with patch.dict(os.environ, self.env), patch("hub.codex_command", return_value=["codex"]), \
                patch("hub.ask_codex", return_value="실행 결과") as ask:
            answer = devices._reply({"project": "work", "action": "codex", "instruction": "질문", "context": "근거"})
            self.assertEqual(answer, "실행 결과")
            binary, path, prompt = ask.call_args.args
            self.assertEqual((binary, path), (["codex"], self.project))
            self.assertIn("근거", prompt)
            self.assertIn("질문", prompt)
            ask.side_effect = RuntimeError("private details")
            with self.assertRaisesRegex(devices.WorkerError, "^codex$"):
                devices._reply({"project": "work", "action": "codex", "instruction": "질문", "context": ""})

    def test_malformed_replies_and_transport_errors_are_safe(self):
        for data in (b"\xff", b"{}", b"private banner", b'{"error":"private details"}',
                     b'{"reply":"\\ud800"}', b'{"reply":""}', b'{"error":"denied"}'):
            with self.subTest(data=data), patch.object(devices, "_exchange", return_value=data):
                with self.assertRaises(RuntimeError) as error:
                    devices.call_device(SPEC, "hi", "")
                self.assertNotIn("private", str(error.exception))
        args = [sys.executable, "-Ic"]
        with self.assertRaisesRegex(RuntimeError, "SSH"):
            devices._exchange([*args, "import sys;sys.stderr.write('private details');sys.exit(42)"], b"")
        with self.assertRaisesRegex(RuntimeError, "크기"):
            devices._exchange([*args, f"print('x'*{devices.MAX_BYTES + 10})"], b"")
        with patch.object(devices, "SSH_TIMEOUT", 0.2), self.assertRaisesRegex(RuntimeError, "시간"):
            devices._exchange([*args, "import time;time.sleep(30)"], b"")


if __name__ == "__main__":
    unittest.main()
