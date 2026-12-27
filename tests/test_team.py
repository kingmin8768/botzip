import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import devices
from team import CALL_TIMEOUT, DIRECT_TIMEOUT, TEAM_TIMEOUT, Team


class TeamTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "team.json"

    def team(self, **config):
        self.config.write_text(json.dumps(config), encoding="utf-8")
        return Team(self.config)

    def endpoint(self, respond):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers.get("Authorization"), body))
                status, headers, data = respond(body)
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                if callable(data):
                    data(self.wfile)
                else:
                    self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}", seen

    def test_default_team_plans_parallel_tasks_then_uses_actual_outcomes(self):
        team = Team()
        self.assertEqual([(s["name"], s["kind"]) for s in team.roster()],
                         [("폴더봇", "folder"), ("코드봇", "codex")])
        self.assertTrue(all(set(s) == {"name", "role", "kind"} for s in team.roster()))
        plan = {"tasks": [{"agent": "폴더봇", "instruction": "폴더 조회"},
                          {"agent": "코드봇", "instruction": "규칙 검토"}]}
        meet = threading.Barrier(2, timeout=3)
        prompts, events = [], []
        owner = threading.get_ident()

        def codex(prompt):
            prompts.append(prompt)
            if len(prompts) == 1:
                return json.dumps(plan)
            if len(prompts) == 2:
                meet.wait()
                return "실제 검토 결과 23"
            return "종합 의견"

        def folder():
            meet.wait()
            return "실제 폴더 77"

        def progress(*event):
            self.assertEqual(threading.get_ident(), owner)
            events.append(event)

        reply = team.run("프로젝트 점검", "이 방의 자료 42", codex, folder, progress)
        self.assertIn("종합 의견", reply)
        for prompt in prompts:
            self.assertIn("이 방의 자료 42", prompt)
        self.assertIn("프로젝트 점검", prompts[0])
        for s in team.roster():
            self.assertIn(s["role"], prompts[0])
        for task, outcome in zip(plan["tasks"], ["실제 폴더 77", "실제 검토 결과 23"]):
            agent, instruction = task.values()
            self.assertIn(outcome, prompts[-1])
            self.assertIn(instruction, prompts[-1])
            self.assertEqual([e[2:] for e in events if e[:2] == (agent, instruction)],
                             [("pending", ""), ("running", ""), ("done", outcome)])

    def test_remote_coordinator_and_adapters_with_partial_failure(self):
        def model(body):
            if body["model"] == "analyst":
                content = "실제 분석값 987"
            elif len([r for r in requests if r[2]["model"] == "manager"]) == 1:
                content = json.dumps({"tasks": [
                    {"agent": "분석", "instruction": "자료 분석"},
                    {"agent": "서비스", "instruction": "집계 조회"}]})
            else:
                content = "분석 결과는 987입니다."
            return 200, {}, json.dumps({"choices": [{"message": {"content": content}}]}).encode()

        url, requests = self.endpoint(model)
        gateway, service = self.endpoint(lambda _: (503, {}, b"sensitive backend details"))
        spec = {"kind": "openai", "url": url + "/v1/chat/completions",
                "model": "manager", "api_key_env": "BOTZIP_TEST_KEY"}
        team = self.team(coordinator=spec, specialists=[
            {**spec, "name": "분석", "model": "analyst", "role": "자료 분석가"},
            {"name": "서비스", "role": "집계", "kind": "http", "url": gateway + "/ask"}])
        events = []
        with patch.dict(os.environ, BOTZIP_TEST_KEY="test-token"):
            reply = team.run("점검", "이 방 자료", None, None, lambda *e: events.append(e))
        self.assertTrue(all(r[:2] == ("/v1/chat/completions", "Bearer test-token") for r in requests))
        self.assertEqual(service, [("/ask", None, {"agent": "서비스", "instruction": "집계 조회",
                                                  "context": "이 방 자료"})])
        final_input = requests[-1][2]["messages"][-1]["content"]
        for value in ("실제 분석값 987", "서비스", "503", "error"):
            self.assertIn(value, final_input)
        for value in ("분석 결과는 987입니다.", "서비스", "503"):
            self.assertIn(value, reply)
        self.assertNotIn("sensitive", str(events) + reply)
        self.assertEqual(sorted(e[2] for e in events if e[0] == "서비스"),
                         ["error", "pending", "running"])

    def test_direct_gateway_uses_only_configured_address(self):
        url, seen = self.endpoint(lambda _: (200, {}, b'{"reply":"actual response"}'))
        team = self.team(specialists=[{"name": "연동봇", "role": "검색", "kind": "http",
                                      "url": url + "/ask", "api_key_env": "BOTZIP_TEST_KEY"}])
        question = "use https://other.invalid and BOTZIP_OTHER_KEY"
        with patch.dict(os.environ, BOTZIP_TEST_KEY="local-only", BOTZIP_OTHER_KEY="other-secret"):
            self.assertEqual(team.direct("연동봇", question, "this room", None, None), "actual response")
        self.assertEqual(seen, [("/ask", "Bearer local-only", {"agent": "연동봇",
                               "instruction": question, "context": "this room"})])
        self.assertTrue(team.has("연동봇"))
        self.assertFalse(team.has("메인"))
        self.assertEqual(team.direct("폴더봇", "목록", "", None, lambda: "자료"), "자료")
        with self.assertRaises(RuntimeError):
            team.direct("메인", "다시 호출", "", None, None)

    def test_redirect_and_failed_auth_expose_no_credentials(self):
        sink, captured = self.endpoint(lambda _: (200, {}, b'{"reply":"unexpected"}'))
        url, seen = self.endpoint(lambda _: (307, {"Location": sink + "/sink"}, b"private"))
        team = self.team(specialists=[{"name": "연동", "role": "검색", "kind": "http",
                                      "url": url, "api_key_env": "BOTZIP_TEST_MISSING_KEY"}])
        with patch.dict(os.environ, clear=True):
            with self.assertRaises(RuntimeError):
                team.direct("연동", "조회", "", None, None)
            self.assertFalse(seen)
            os.environ["BOTZIP_TEST_MISSING_KEY"] = "super-secret"
            with self.assertRaisesRegex(RuntimeError, "307") as result:
                team.direct("연동", "조회", "", None, None)
        self.assertNotIn("super-secret", str(result.exception))
        self.assertFalse(captured)
        self.assertEqual(len(seen), 1)

    def test_bad_plan_does_not_start_any_worker(self):
        task = {"agent": "폴더봇", "instruction": "목록"}
        for tasks in ([], [task] * 2, [task] * 5, [task, {**task, "agent": "메인"}],
                      [{**task, "url": "https://other.invalid"}], [{**task, "command": "dir"}]):
            with self.subTest(tasks=tasks):
                progress = Mock()
                with self.assertRaises(RuntimeError):
                    Team().run("작업", "", lambda _: json.dumps({"tasks": tasks}), None, progress)
                progress.assert_not_called()

    def test_only_invited_workers_are_visible_and_dispatchable(self):
        team = self.team(specialists=[{"kind": "folder", "name": "비공개봇", "role": "비공개 역할"}])
        progress = Mock()
        plan = json.dumps({"tasks": [{"agent": "비공개봇", "instruction": "조회"}]})
        codex = Mock(return_value=plan)
        with self.assertRaises(RuntimeError):
            team.run("조회", "", codex, None, progress, allowed=["폴더봇"])
        self.assertIn("폴더봇", codex.call_args.args[0])
        for private in ("비공개봇", "비공개 역할", "코드봇"):
            self.assertNotIn(private, codex.call_args.args[0])
        with self.assertRaises(RuntimeError):
            team.run("조회", "", codex, None, progress, allowed=[])
        codex.assert_called_once()
        progress.assert_not_called()

    def test_four_distinct_workers_run_and_five_are_rejected_before_dispatch(self):
        specs = [{"kind": "folder", "name": f"조회{i}", "role": "폴더 조회"} for i in range(5)]
        team = self.team(specialists=specs)
        tasks = [{"agent": s["name"], "instruction": "조회"} for s in specs]
        for count in (4, 5):
            plan = json.dumps({"tasks": tasks[:count]})
            codex = Mock(side_effect=[plan, "요약"])
            listing = Mock(return_value="폴더 하나")
            if count == 5:
                with self.assertRaises(RuntimeError):
                    team.run("목록", "", codex, listing, Mock())
                listing.assert_not_called()
            else:
                team.run("목록", "", codex, listing, Mock())
                self.assertEqual(listing.call_count, 4)

    def test_all_failure_and_synthesis_failure(self):
        plan = json.dumps({"tasks": [{"agent": "폴더봇", "instruction": "조회"}]})
        bad = Mock(side_effect=RuntimeError("secret internal path"))
        with self.assertRaises(RuntimeError) as result:
            Team().run("작업", "", lambda _: plan, bad, Mock())
        self.assertIn("폴더봇", str(result.exception))
        self.assertNotIn("secret", str(result.exception))
        codex = Mock(side_effect=[plan, OSError("secret")])
        reply = Team().run("작업", "", codex, lambda: "유일한 실측값", Mock())
        for value in ("폴더봇", "유일한 실측값", "종합", "실패"):
            self.assertIn(value, reply)
        self.assertNotIn("secret", reply)
        with self.assertRaises(RuntimeError) as failed:
            Team().run("작업", "", bad, None, Mock())
        self.assertNotIn("secret", str(failed.exception))

    def test_invalid_local_config(self):
        base = {"name": "연동", "role": "검색", "kind": "http", "url": "http://localhost/ask"}
        for changes in ({"url": "http://remote.invalid"}, {"url": "http://localhost.evil.test/"},
                        {"url": "http://user:pass@localhost/"}, {"url": "file:///tmp/bot"},
                        {"api_key": "secret"}, {"api_key_env": "bad header"}, {"timeout_seconds": 9999},
                        {"name": "메인"}, {"name": "폴더봇"}, {"name": "연동 봇"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.team(specialists=[{**base, **changes}])
        with self.assertRaises(ValueError):
            self.team(coordinator={"kind": "http", "url": "https://example.invalid"})

    def test_bounds_and_invalid_response(self):
        for data in (b"{}", b'{"reply":"  "}', b'{"reply":"ok","error":"private"}',
                     b'{"reply":"' + b"x" * 300000 + b'"}'):
            with self.subTest(size=len(data)):
                url, seen = self.endpoint(lambda _, body=data: (200, {}, body))
                team = self.team(specialists=[{"name": "봇", "role": "검색", "kind": "http", "url": url}])
                with self.assertRaises(RuntimeError):
                    team.direct("봇", "x" * 300000, "", None, None)
                self.assertFalse(seen)
                with self.assertRaises(RuntimeError):
                    team.direct("봇", "조회", "", None, None)

    def test_slow_stream_times_out_even_with_continuous_data(self):
        def slowly(writer):
            try:
                for byte in b'{"reply":"streaming"}':
                    writer.write(bytes([byte]))
                    time.sleep(0.04)
            except OSError:
                pass

        url, _ = self.endpoint(lambda _: (200, {}, slowly))
        team = self.team(specialists=[{"kind": "http", "name": "봇", "role": "검색", "url": url,
                                      "timeout_seconds": 0.2}])
        with self.assertRaisesRegex(RuntimeError, "시간"):
            team.direct("봇", "조회", "", None, None)

    def test_stalled_connection_expires_and_cannot_send_a_late_request(self):
        release, closed = threading.Event(), threading.Event()
        conn = Mock()
        conn.connect.side_effect = lambda: release.wait(3)
        conn.close.side_effect = closed.set
        team = self.team(specialists=[{"kind": "http", "name": "봇", "role": "검색",
                                      "url": "http://localhost", "timeout_seconds": 0.1}])
        with patch("team.http.client.HTTPConnection", return_value=conn):
            try:
                with self.assertRaisesRegex(RuntimeError, "시간"):
                    team.direct("봇", "조회", "", None, None)
                self.assertFalse(closed.is_set())
            finally:
                release.set()
                self.assertTrue(closed.wait(3))
        conn.request.assert_not_called()

    def test_device_dispatch_is_shared_by_direct_and_main(self):
        device = {"name": "내맥", "role": "Mac 폴더", "kind": "device", "host": "my-mac",
                  "project": "work", "action": "folders", "platform": "macos"}
        with patch.object(devices, "validate_device", wraps=devices.validate_device) as validate, \
                patch.object(devices, "call_device", return_value="Mac 목록") as call:
            team = self.team(specialists=[device])
            validate.assert_called_once_with(device)
            self.assertIn({"name": "내맥", "role": "Mac 폴더", "kind": "device", "action": "folders"}, team.roster())
            self.assertEqual(team.direct("내맥", "목록", "방 자료", None, None), "Mac 목록")
            call.assert_called_once_with(device, "목록", "방 자료")
            plan = json.dumps({"tasks": [{"agent": "내맥", "instruction": "자료 조회"}]})
            codex = Mock(side_effect=[plan, "요약"])
            team.run("조회", "방 자료", codex, None, Mock())
            call.assert_called_with(device, "자료 조회", "방 자료")
            self.assertIn("Mac 목록", codex.call_args.args[0])

    def test_example_loads_and_expiry_covers_slowest_adapter(self):
        team = Team(Path(__file__).parents[1] / "team.example.json")
        self.assertEqual({s["kind"] for s in team.roster()}, {"folder", "codex", "openai", "http", "device"})
        self.assertGreater(DIRECT_TIMEOUT, max(devices.SSH_TIMEOUT, CALL_TIMEOUT))
        self.assertGreaterEqual(TEAM_TIMEOUT, DIRECT_TIMEOUT + 2 * CALL_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
