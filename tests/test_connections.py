from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from uuid import uuid4

import bridge
import connections
from hub import Handler, Problem, Room
import team
import workspace


class ConnectionsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.db = self.path/"chat.sqlite3"
        self.room = Room(self.path, self.db)
        self.registry = self.room.connections

    def create(self, spec, **kwargs):
        return self.registry.connect({"room":1, "label":"공유 연결", "spec":spec, **kwargs}, 8765)

    def bot(self, conn_id, name, role):
        with closing(self.room.connect()) as db, db:
            return self.registry.invite(db, {"room":1, "connection":conn_id, "name":name,"role":role},
                                        {"코드봇","폴더봇"}, True)

    def send(self, name, question):
        return self.room.send({"room":1,"token":str(uuid4()),"body":f"@{name} {question}"})

    def test_local_models_only_uses_a_known_provider_without_credentials(self):
        with patch("team._http", return_value={"data": [
                {"id": "reader"}, None, {"id": "reader"}, {"id": 17},
                {"id": "a\nb"}, {"id": "writer:1"}, {"id": ""}]}) as call:
            for args in [{"provider": "https://example.org"}, {"provider": []},
                         {"provider": "Ollama", "secret": "do-not-send"}, {"provider": "Ollama", "room": 99}]:
                with self.assertRaises(ValueError):
                    self.registry.models({"room": 1, **args})
            call.assert_not_called()
            self.assertEqual(self.registry.models({"room": 1, "provider": "Ollama"}),
                             {"models": ["reader", "writer:1"]})
            call.assert_called_once_with({"url": "http://127.0.0.1:11434/v1/models", "timeout_seconds": 5}, None)
            call.return_value = {"data": {}}
            with self.assertRaises(ValueError):
                self.registry.models({"room": 1, "provider": "LM Studio"})

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_choose_a_local_model_invite_and_receive_a_real_http_reply(self):
        from playwright.sync_api import expect, sync_playwright

        requests = []

        class LocalServer(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, payload):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

            def do_GET(self):
                requests.append((self.path, self.headers.get("Authorization")))
                if len(requests) == 1:
                    return self.send_error(503, "server-internal-diagnostic")
                self.reply({"data": [{"id": "reader"}, {"id": "writer"}]})

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, payload["model"]))
                message = json.loads(payload["messages"][-1]["content"])["instruction"]
                match = re.search("BOTZIP-[a-f0-9]+", message)
                content = match[0] if match else "받은 질문 · " + message
                self.reply({"choices": [{"finish_reason": "stop", "message": {"content": content}}]})

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, \
                ThreadingHTTPServer(("127.0.0.1", 0), LocalServer) as local, \
                patch.dict(connections.LOCAL_MODELS, {"Ollama": f"http://127.0.0.1:{local.server_port}/v1"}), \
                sync_playwright() as pw:
            server.room = self.room
            for service in (local, server):
                threading.Thread(target=service.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 360, "height": 760})
                page.set_default_timeout(5500)
                page.goto(f"http://127.0.0.1:{server.server_port}/connect?room=1")
                page.get_by_role("button", name="Ollama").click()
                self.assertEqual(requests, [])
                expect(page.locator("#structured-plans")).to_be_checked()
                expect(page.locator("#server-host")).to_contain_text("127.0.0.1")
                expect(page.locator("#endpoint")).to_be_hidden()
                page.locator("#server-settings summary").click()
                page.locator("#token").fill("test-value")
                page.locator("#endpoint").fill("https://different.example/v1/chat/completions")
                expect(page.locator("#token")).to_have_value("")
                expect(page.locator("#structured-plans")).not_to_be_checked()
                expect(page.locator("#list-models")).to_be_hidden()
                page.locator("#back-methods").click()
                page.get_by_role("button", name="Ollama").click()
                page.locator("#list-models").click()
                expect(page.locator("#model-status")).to_contain_text("모델이 로드된 뒤 다시 시도")
                expect(page.locator("#model-status")).not_to_contain_text("server-internal-diagnostic")
                expect(page.locator("#list-models")).to_be_enabled()
                expect(page.locator("#model")).to_be_visible()
                page.locator("#list-models").click()
                page.locator("#available-models").select_option("writer")
                expect(page.locator("#model")).to_have_value("writer")
                expect(page.locator("#model")).to_be_hidden()
                page.locator("#available-models").select_option("")
                expect(page.locator("#model")).to_be_visible()
                page.locator("#available-models").select_option("writer")
                self.assertEqual(requests, [("/v1/models", None)] * 2)
                page.locator("#connect").click()
                expect(page.locator("#bot-name")).to_be_visible()
                page.locator("#bot-name").fill("작가봇")
                page.locator("#role").fill("글쓰기")
                page.locator("#bot-form button[type=submit]").click()
                expect(page.locator("#body")).to_have_value("@작가봇 ")
                page.locator("#body").fill("@작가봇 안녕하세요")
                page.locator("#send").click()
                expect(page.locator(".reply")).to_contain_text("받은 질문 · 안녕하세요")
                self.assertEqual(requests[2:], [("/v1/chat/completions", "writer")] * 2)
                browser.close()
            finally:
                server.shutdown()
                local.shutdown()

    def test_local_example_replies_to_the_instruction_only(self):
        from examples.word_count import WordCount
        from urllib.error import HTTPError

        with ThreadingHTTPServer(("127.0.0.1", 0), WordCount) as server:
            url = f"http://127.0.0.1:{server.server_port}/ask"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = self.create({"kind": "http", "url": url})
                self.bot(conn["id"], "글자봇", "글자 수 확인")
                self.send("글자봇", "봇집 첫 연결")
                self.send("글자봇", "Hi")
                self.assertEqual([turn["reply"] for turn in self.room.history()],
                                 ["공백 포함 7자 · 3어절", "공백 포함 2자 · 1어절"])
                headers = {"Content-Type": "application/json"}
                for body in (b"[]", b'{"instruction":null}', b"invalid"):
                    request = Request(url, data=body, headers=headers)
                    with self.assertRaises(HTTPError) as error:
                        urlopen(request, timeout=3)
                    with error.exception as response:
                        self.assertEqual(response.code, 400)

                limit = 256 * 1024
                body = b'{"instruction":"Hi"}'.ljust(limit)
                with urlopen(Request(url, data=body, headers=headers), timeout=3) as response:
                    self.assertEqual(json.load(response)["reply"], "공백 포함 2자 · 1어절")

                # The server rejects the length before reading. Sending a body
                # here can race the socket close and hide the 413 on macOS.
                oversized = {**headers, "Content-Length": str(limit + 1)}
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(url, data=b"", headers=oversized), timeout=3)
                with error.exception as response:
                    self.assertEqual(response.code, 413)
            finally:
                server.shutdown()
                thread.join()

    def test_managed_dots_uses_private_key_and_waits_for_subscription(self):
        dots = self.room.dots
        setup = {
            "public_base_url": "https://bridge.example.org",
            "redirect_uri": "https://chatgpt.com/connector/oauth/callback",
            "owner_key": "owner-private",
            "api_key": "dot-test-api-key",
        }
        with patch.object(dots, "running", return_value=True), patch.object(dots, "_settings", return_value=setup), \
                patch.object(dots, "_get", side_effect=[{"subscriptions": []}, {
                    "subscriptions": [{"channel": "default"}],
                }]):
            with self.assertRaisesRegex(ValueError, "구독"):
                dots.connection()
            spec, secret = dots.connection()
            self.assertEqual(spec, {"kind":"openai", "url":"http://127.0.0.1:8766/v1/chat/completions",
                                    "model":"dots", "timeout_seconds":660})
            self.assertEqual(secret, setup["api_key"])
            self.assertNotIn("api_key", dots.status())
            self.assertNotIn("owner_key", dots.status())

    def test_managed_dots_rejects_invalid_public_url_before_install(self):
        dots = self.room.dots
        with patch.object(dots, "_install") as install:
            for url in ("http://bridge.example.org", "https://127.0.0.1", "https://bridge.example.org/mcp"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    dots.configure(url, "")
            with self.assertRaises(ValueError):
                dots.configure("https://bridge.example.org", "https://wrong.example.org/oauth")
            install.assert_not_called()

    def test_embedded_python_can_run_without_the_optional_venv_module(self):
        with patch.dict("sys.modules", {"venv": None}), patch("dots_runtime.subprocess.run") as install:
            with self.assertRaisesRegex(RuntimeError, "venv"):
                self.room.dots._install()
            install.assert_not_called()

    @patch("credential_vault.save", new=lambda token: None)
    def test_managed_dots_connection_uses_the_existing_bot_registration_flow(self):
        spec = {"kind":"openai", "url":"http://127.0.0.1:8766/v1/chat/completions",
                "model":"dots", "timeout_seconds":660}
        secret = "bridge-private-key"
        seen = []

        def invoke(current, prompt, context, project, token):
            seen.append((current["model"], token))
            return re.search(r"BOTZIP-[a-f0-9]+", prompt)[0]

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                request = Request(f"http://127.0.0.1:{server.server_port}/api/connections/dots",
                                  data=b'{"room":1}',
                                  headers={"Content-Type":"application/json", "X-Botzip":"1"})
                with patch.object(self.room.dots, "connection", return_value=(spec, secret)), \
                        patch.object(self.registry, "invoke", side_effect=invoke):
                    with urlopen(request, timeout=4) as response:
                        record = json.load(response)
                self.assertEqual(record["status"], "verified")
                self.assertNotIn(secret, json.dumps(record))
                self.assertEqual(seen, [("dots", secret)])
                bot = self.bot(record["id"], "dot", "답변")
                self.assertEqual(bot["name"], "dot")
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_agent_presets_reset_destinations_and_only_select_the_intended_bridge(self):
        from playwright.sync_api import expect, sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as playwright:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = playwright.chromium.launch()
                page = browser.new_page()
                base = f"http://127.0.0.1:{server.server_port}"
                page.goto(base + "/connect?room=1&new=1")
                page.locator("#agent-methods summary").click()
                services = page.locator("#agent-service")
                expect(page.locator("#agent-prompt")).to_have_value(re.compile("가능한 가장 짧은"))
                services.select_option("Muse")
                page.locator("#agent-direct").click()
                expect(page.locator("#mcp-url")).to_have_value("http://127.0.0.1:47821/mcp")
                page.route("**/api/connections/tools", lambda route: route.fulfill(json={"tools": [
                    {"name": "muse_generate", "fields": ["prompt"]},
                    {"name": "muse_chat", "fields": ["prompt", "conversation_id", "request_id"]},
                ]}))
                page.locator("#discover").click()
                expect(page.locator("#mcp-tool")).to_have_value("muse_chat")
                expect(page.locator("#mcp-field")).to_have_value("prompt")
                self.assertEqual(json.loads(page.locator("#mcp-args").input_value()), {"wait_seconds": 50})
                page.locator("#mcp-url").fill("https://different.example/mcp")
                page.locator("#back-methods").click()
                services.select_option("Grok Bot")
                page.locator("#agent-direct").click()
                expect(page.locator("#mcp-source")).to_have_value("local")
                expect(page.locator("#mcp-local")).to_have_value("")
                expect(page.locator("#discover")).to_be_disabled()
                page.locator("#back-methods").click()
                page.locator('[data-method="openai"]').click()
                page.locator("#endpoint").fill("https://different.example/v1/chat/completions")
                page.locator("#model").fill("previous-model")
                page.locator("#back-methods").click()
                services.select_option("dots")
                expect(page.locator("#dots-setup")).to_be_visible()
                expect(page.locator("#dots-setup")).to_contain_text("dots/bridge.toml")
                expect(page.locator("#dots-save")).to_be_disabled()
                page.locator("#agent-direct").click()
                expect(page.locator("#endpoint")).to_have_value("http://127.0.0.1:8766/v1/chat/completions")
                expect(page.locator("#model")).to_have_value("dots")
                expect(page.locator("#model-timeout")).to_have_value("660")
                page.locator("#back-methods").click()
                page.locator('[data-method="openai"]').click()
                expect(page.locator("#endpoint")).to_have_value("")
                expect(page.locator("#model")).to_have_value("")
                expect(page.locator("#model-timeout")).to_have_value("")
            finally:
                server.shutdown()
                thread.join()

    def test_model_api_slow_reply_stays_pending_and_returns_to_its_direct_room(self):
        working, release = threading.Event(), threading.Event()

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                instruction = json.loads(body["messages"][-1]["content"])["instruction"]
                marker = re.search(r"BOTZIP-[0-9a-f]+", instruction)
                if not marker:
                    working.set()
                    release.wait(8)
                reply = marker.group() if marker else "개인톡 응답"
                data = json.dumps({"choices":[{"message":{"content":reply}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                spec = {"kind":"openai", "url":f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                        "model":"dots", "timeout_seconds":660}
                connection = self.create(spec)
                self.bot(connection["id"], "닷", "테스트")
                with closing(self.room.connect()) as db, db:
                    direct = workspace.open_direct(db, {"project":1, "name":"닷"}, {"닷"})["id"]
                with ThreadPoolExecutor(1) as pool:
                    result = pool.submit(self.room.send, {"room":direct, "token":str(uuid4()), "body":"연결 테스트"})
                    try:
                        self.assertTrue(working.wait(5))
                        with patch("hub.time.time", return_value=time.time()+180):
                            self.assertEqual(self.room.history(direct)[0]["status"], "pending")
                            with self.assertRaises(Problem) as duplicate:
                                self.room.send({"room":direct, "token":str(uuid4()), "body":"두 번째 요청"})
                            self.assertEqual(duplicate.exception.status, 429)
                    finally:
                        release.set()
                    self.assertEqual(self.room.history(direct)[0]["id"], result.result(timeout=5))
                self.assertEqual(self.room.history(direct)[0]["reply"], "개인톡 응답")
                self.assertEqual(self.room.history(1), [])
                with self.assertRaises(ValueError):
                    self.create({**spec, "timeout_seconds":661})
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_mobile_chat_list_opens_and_reuses_a_bot_direct_room(self):
        from playwright.sync_api import expect, sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as playwright:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = playwright.chromium.launch()
                page = browser.new_page(viewport={"width": 390, "height": 844})
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                expect(page.get_by_role("heading", name="단체방")).to_be_visible()
                expect(page.get_by_role("heading", name="개인톡")).to_be_visible()
                expect(page.get_by_role("main")).to_be_hidden()
                page.get_by_role("link", name=re.compile("^프로젝트 대화방")).click()
                page.locator('[data-start="메인"]').click()
                expect(page.locator("#codex-note")).to_contain_text("최근 대화 최대 3건")
                page.get_by_role("button", name=re.compile("로그인 없이")).click()
                expect(page.locator("#body")).to_have_value(re.compile("^@폴더봇 "))
                expect(page.locator("#codex-note")).not_to_contain_text("최근 대화")
                expect(page.locator("#messages")).to_be_empty()
                page.get_by_role("link", name="채팅 목록").click()
                search = page.get_by_role("searchbox", name="대화 검색")
                search.fill("폴더봇")
                page.get_by_role("button", name=re.compile(r"^폴더봇")).click()
                expect(page.get_by_role("heading", name="폴더봇", exact=True)).to_be_visible()
                expect(page.get_by_role("heading", name="개인톡")).to_be_hidden()
                room_url = page.url
                page.locator("#body").fill("목록을 보여줘")
                page.get_by_role("button", name="메시지 보내기").click()
                expect(page.locator("#messages")).to_contain_text("최상위 폴더")
                page.get_by_role("link", name="채팅 목록").click()
                direct = page.get_by_role("link", name=re.compile(r"^폴더봇"))
                expect(direct).to_contain_text("최상위 폴더")
                direct.click()
                expect(page).to_have_url(room_url)
                expect(page.locator("#messages")).to_contain_text("목록을 보여줘")
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_messenger_shortcuts_and_graph_on_a_narrow_screen(self):
        from playwright.sync_api import expect, sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as playwright:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = playwright.chromium.launch()
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/?room=1")
                expect(page.locator("#welcome")).to_be_visible()
                expect(page.locator("#direct-rooms .row-heading strong")).to_have_text(["폴더봇", "코드봇"])
                page.get_by_role("button", name="프로젝트 구조 물어보기").click()
                expect(page.locator("#body")).to_have_value(re.compile("^@코드봇 "))
                page.get_by_role("button", name="채팅 목록 접기").click()
                expect(page.locator("#sidebar")).to_be_hidden()
                page.keyboard.press("Control+k")
                expect(page.locator("#chat-search")).to_be_focused()
                page.locator('[data-start="폴더봇"]').click()
                page.locator("#send").click()
                expect(page.get_by_role("button", name="답변 복사")).to_be_visible()
                page.get_by_role("button", name="코드봇에게 전달").click()
                expect(page.locator("#body")).to_have_value(re.compile("^@코드봇 "))
                page.locator("#cancel").click()
                page.locator("#body").fill("책방 → 연다 → 독서 모임")
                page.locator("#send").click()
                expect(page.locator("#messages")).to_contain_text("독서 모임")
                page.locator("#graph-link").click()
                expect(page.locator(".kg-canvas canvas").first).to_be_visible()
                for width in (320, 390, 768, 1280):
                    page.set_viewport_size({"width": width, "height": 780})
                    page.get_by_role("button", name="화면에 맞추기").click()
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                page.get_by_role("button", name="이 관계로 질문").click()
                expect(page.locator("#forward")).to_contain_text("독서 모임")
                expect(page.locator("#body")).to_be_focused()
                self.assertEqual(errors, [])
            finally:
                server.shutdown()
                thread.join()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_new_connection_and_saved_bot_in_another_room(self):
        from playwright.sync_api import expect, sync_playwright

        with closing(self.room.connect()) as db, db:
            other = workspace.save_room(db, {"project": 1, "name": "편집실", "members": []}, set())["id"]
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as playwright:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = playwright.chromium.launch()
                page = browser.new_page(viewport={"width": 390, "height": 844})
                base = f"http://127.0.0.1:{server.server_port}/connect?room="
                page.route("**/api/connections?room=1", lambda route: route.abort(), times=1)
                page.goto(base + "1")
                page.get_by_role("button", name="다시 불러오기").click()
                page.locator("[data-method=device]").click()
                page.locator("#platform").select_option("windows")
                expect(page.locator("#setup-command")).to_have_text("python -I setup.py")
                page.locator("#platform").select_option("linux", timeout=3000)
                expect(page.locator("#setup-command")).to_have_text("python3 -I setup.py")
                page.get_by_label("허브에 등록한 SSH 별칭").fill("linux-pc")
                page.locator("#back-methods").click()
                page.locator(".other-methods summary").click()
                page.locator("[data-method=manual]").click()
                page.get_by_label("연결 이름").fill("편집 계정")
                page.locator("#connect").click()
                expect(page.locator("#selected-label")).to_have_text("편집 계정")
                page.locator("#add-bot").click()
                page.get_by_label("대화방에서 부를 이름").fill("교정")
                page.get_by_label("맡길 역할").fill("맞춤법 검토")
                page.get_by_role("button", name="봇 만들고 대화방에서 부르기").click()
                expect(page.locator("#body")).to_have_value(re.compile("^@교정 "))
                page.goto(base + str(other))
                expect(page.locator("#room-title")).to_have_text("편집실")
                page.get_by_role("button", name="이 방에 초대").click()
                expect(page.locator("#body")).to_have_value(re.compile("^@교정 "))
                page.goto(base + str(other))
                expect(page.get_by_role("button", name="이 방에서 부르기")).to_be_visible()
                expect(page.locator("#destinations")).to_have_text("@교정")
                page.locator("#rail-toggle").click()
                expect(page.locator("#graph-link")).to_have_attribute("href", f"/?room={other}&tab=graph")
            finally:
                server.shutdown()
                thread.join()

    def test_one_login_two_bot_identities_and_role_specific_history(self):
        with patch("subscription.call", return_value="응답") as runner:
            def answer(name, prompt, project, data):
                marker = re.search(r"BOTZIP-[0-9a-f]+", prompt)
                return marker.group() if marker else "제 답변"
            runner.side_effect = answer
            c = self.create({"kind":"subscription","runner":"codex"})
            for name in ("검토", "설계"):
                self.bot(c["id"], name, name+" 담당")
            self.send("검토","첫 검토")
            self.send("설계","설계 질문")
            prompt = runner.call_args.args[1]
            self.assertIn("설계 담당",prompt)
            self.assertNotIn("첫 검토",prompt)
            self.send("검토","후속 검토")
            self.assertIn("첫 검토", runner.call_args.args[1])
            self.assertNotIn("설계 질문", runner.call_args.args[1])
        restored = Room(self.path,self.db)
        with closing(restored.connect()) as db:
            items = restored.connections.describe(db,1,True)["connections"]
        self.assertEqual(len(items),1)
        self.assertEqual([b["name"] for b in items[0]["bots"]], ["검토","설계"])

    def test_manual_reply_once_disconnect_and_history(self):
        c=self.create({"kind":"manual", "service":"기존 비서", "url":"https://example.org/chat"})
        self.bot(c["id"],"비서","원래 계정")
        turn=self.send("비서","이번 주 일정")
        self.assertEqual(self.room.history()[0]["status"],"waiting_user")
        response={"room":1,"turn":turn,"reply":"오후 회의"}
        with closing(self.room.connect()) as db, db:
            for _ in range(2):
                self.registry.manual_reply(db,response)
            with self.assertRaises(ValueError):
                self.registry.manual_reply(db,{**response,"reply":"다른 결과"})
            self.registry.disconnect(db,{"room":1,"id":c["id"]})
        self.assertEqual(self.room.history()[0]["reply"],"오후 회의")

    def test_echoing_a_probe_does_not_verify_a_subscription(self):
        with patch("subscription.call", side_effect=lambda runner, prompt, project, directory: prompt):
            with self.assertRaisesRegex(ValueError, "확인 문자열"):
                self.create({"kind":"subscription","runner":"codex"})
        with closing(self.room.connect()) as db:
            self.assertEqual(self.registry.describe(db, 1, True)["connections"], [])

    def test_model_probe_has_one_field_and_never_accepts_a_prompt_echo(self):
        spec = {"kind": "openai", "url": "http://127.0.0.1:8080/v1/chat/completions", "model": "test"}

        def small_model(config, system, payload, codex, token):
            if set(payload) != {"instruction"}:
                return json.dumps(payload)
            return re.fullmatch("Reply with only this code: (BOTZIP-[0-9a-f]+)", payload["instruction"])[1]

        with patch("team._answer", side_effect=lambda c, s, data, *args: data["instruction"]):
            with self.assertRaisesRegex(ValueError, "확인 문자열"):
                self.create(spec)
        with patch("team._answer", side_effect=small_model) as call:
            self.assertEqual(self.create(spec)["status"], "verified")
            call.assert_called_once()

    def test_paired_replies_are_scoped_and_revoke_invalidates_token(self):
        c=self.create({"kind":"paired","service":"내 에이전트"})
        entry=next(iter(c["config"]["mcpServers"].values()))
        credential=entry["env"]["BOTZIP_BRIDGE_TOKEN"]
        self.bot(c["id"],"도구봇","문서 검토")
        turn=self.send("도구봇","결과 정리")
        with closing(self.room.connect()) as db, db:
            bridge.handle(db, credential,"hello",{})
            item, = bridge.handle(db, credential,"inbox",{})["items"]
            self.assertEqual((item["turn"],item["role"]),(turn,"문서 검토"))
            bridge.handle(db,credential,"reply",{"turn":turn,"reply":"정리 완료"})
            desc=self.registry.describe(db,1,True)
            self.assertEqual(desc["connections"][0]["status"],"paired")
            self.assertNotIn(credential,json.dumps(desc))
            self.registry.disconnect(db,{"room":1,"id":c["id"]})
            with self.assertRaises(PermissionError):
                bridge.handle(db,credential,"inbox",{})

    def test_token_storage_and_address_binding(self):
        spec={"kind":"http","url":"https://example.org/bot"}
        token="private-value-"+uuid4().hex
        with patch("team._http",return_value={"reply":"ok"}) as api, patch("credential_vault.save", return_value=None):
            c=self.create(spec,secret=token)
            self.bot(c["id"],"조회","업무 조회")
            self.send("조회","질문")
            self.assertEqual(api.call_args.args[-1],token)
            with self.assertRaises(ValueError):
                self.registry.connect({"room":1,"id":c["id"],"spec":{**spec,"url":"https://elsewhere.invalid"}},8765)
        with closing(self.room.connect()) as db:
            self.assertNotIn(token,json.dumps(self.registry.describe(db,1,True)))
            self.assertNotIn(token.encode(),self.db.read_bytes())
            expected="verified" if db.execute("SELECT secret FROM connections").fetchone()[0] else "key_required"
            self.assertEqual(Room(self.path,self.db).connections.describe(db,1,True)["connections"][0]["status"],expected)

    def test_vault_reference_survives_restart_and_is_removed_on_disconnect(self):
        spec = {"kind": "http", "url": "https://example.org/bot"}
        ref = b"botzip-vault:v1:" + b"0" * 32
        with (patch("connections.WINDOWS_STORAGE", False),
              patch("credential_vault.save", return_value=ref) as save,
              patch("credential_vault.load", return_value="server-token") as load,
              patch("credential_vault.remove") as remove,
              patch("team._http", return_value={"reply":"ok"}) as remote):
            c = self.create(spec, secret="server-token")
            self.bot(c["id"], "봇", "조회")
            self.room = Room(self.path, self.db)
            self.send("봇", "질문")
            save.assert_called_once_with("server-token")
            load.assert_called_once_with(ref)
            self.assertEqual(remote.call_args.args[-1], "server-token")
            self.room.connections.close_connection({"room":1, "id":c["id"]})
            remove.assert_called_once_with(ref)
            self.assertNotIn(b"server-token", self.db.read_bytes())

    def test_existing_bot_runs_automatically_in_its_room_and_survives_restart(self):
        source = self.create({"kind": "paired"})
        token = next(iter(source["config"]["mcpServers"].values()))["env"]["BOTZIP_BRIDGE_TOKEN"]
        self.bot(source["id"], "검토", "원래 봇")
        earlier = self.send("검토", "이전 수신함 요청")
        spec = {"kind": "http", "url": "http://127.0.0.1:8765/bot"}
        with patch("team._http", return_value={"reply": "담당자 답변"}) as remote:
            target = self.registry.connect({"room": 1, "label": "검토 API", "spec": spec}, 8765)
            with closing(self.room.connect()) as db, db:
                self.registry.set_automatic(db, {"room": 1, "id": source["id"], "target": target["id"]})
                db.execute("UPDATE rooms SET members=? WHERE id=1", (json.dumps(["검토"]),))
                other = workspace.save_room(db, {"project": 1, "name": "다른 방", "members": []}, {"검토"})["id"]
            self.room = Room(self.path, self.db)
            data = {"room": 1, "token": str(uuid4()), "body": "@검토 검토해 줘"}
            direct = self.room.send(data)
            self.assertEqual(self.room.send(data), direct)
            with self.assertRaises(Problem):
                self.room.send({**data, "room": other, "token": str(uuid4())})
            with patch("hub.ask_codex", side_effect=[
                '{"tasks":[{"agent":"검토","instruction":"원문 검토"}]}', "메인 종합"
            ]):
                main = self.send("메인", "맡겨 줘")
            self.assertEqual(remote.call_count, 3)  # Connection check, direct turn, delegation.
            self.assertEqual(remote.call_args.args[1]["agent"], "검토")
            history = {t["id"]: t for t in self.room.history()}
            self.assertEqual(history[direct]["reply"], "담당자 답변")
            self.assertNotIn("handoff", history[direct])
            child, = [t for t in history.values() if t["parent"] == main]
            self.assertEqual((child["bot"], child["reply"]), ("검토", "담당자 답변"))
            self.assertIn("담당자 답변", history[main]["reply"])
            self.assertEqual(self.room.history(other), [])
            with (patch("team._http", side_effect=RuntimeError("봇 서버 응답 실패")) as failed,
                  patch("hub.ask_codex", return_value='{"tasks":[{"agent":"검토","instruction":"확인"}]}')):
                lead = self.send("메인", "다시 검토해 줘")
                failed.assert_called_once()
            error, = [t for t in self.room.history() if t["parent"] == lead]
            self.assertEqual((error["status"], error["reply"]), ("error", "봇 서버 응답 실패"))
            with closing(self.room.connect()) as db, db:
                pending = bridge.handle(db, token, "inbox", {})["items"]
                self.assertEqual([t["turn"] for t in pending], [earlier])
                bridge.handle(db, token, "reply", {"turn": earlier, "reply": "이전 답변"})
                self.registry.disconnect(db, {"room": 1, "id": target["id"]})
                saved = self.registry.describe(db, 1, True)["connections"][0]
                self.assertEqual(saved["status"], "offline")
            with self.assertRaises(Problem):
                self.send("검토", "해제 후 요청")
            self.assertEqual(remote.call_count, 3)

    def test_room_main_uses_selected_model_for_plan_and_summary(self):
        spec={"kind":"openai","url":"https://example.org/v1/chat/completions","model":"model"}
        def model(config,system,payload,codex,token):
            if config.get("probe"):
                return re.search(r"BOTZIP-[0-9a-f]+", payload["instruction"]).group()
            if system == team.PLAN:
                self.assertEqual(payload["goal"], "이 방의 폴더를 확인해줘")
                return json.dumps({"tasks":[{"agent":"폴더봇","instruction":"목록"}]})
            self.assertEqual(system, team.SYNTHESIZE)
            self.assertEqual(payload["outcomes"][0]["status"], "done")
            return "종합 완료"
        with patch("team._answer",side_effect=model) as call:
            c=self.create(spec)
            with closing(self.room.connect()) as db,db:
                self.registry.set_main(db,{"room":1,"id":c["id"]})
            self.send("메인","이 방의 폴더를 확인해줘")
            self.assertIn("종합 완료",self.room.history()[0]["reply"])
            self.assertEqual(call.call_count,3)

    def test_structured_plan_only_constrains_the_invited_workers_and_only_during_planning(self):
        spec = {"kind": "openai", "url": "http://127.0.0.1:8080/v1/chat/completions",
                "model": "local", "structured_plans": True}
        with self.assertRaises(ValueError):
            self.create({**spec, "structured_plans": "yes"})

        def model(config, request, token):
            system, user = request["messages"]
            payload = json.loads(user["content"])
            if system["content"] == team.PLAN:
                schema = request["response_format"]["json_schema"]["schema"]
                tasks = schema["properties"]["tasks"]
                self.assertEqual(tasks["maxItems"], 1)
                self.assertEqual(tasks["items"]["properties"]["agent"]["enum"], ["폴더봇"])
                content = json.dumps({"tasks": [{"agent": "폴더봇", "instruction": "폴더 목록"}]})
            else:
                self.assertNotIn("response_format", request)
                content = ("답변 완료" if "outcomes" in payload else
                           re.search(r"BOTZIP-[0-9a-f]+", payload["instruction"])[0])
            return {"choices": [{"message": {"content": content}}]}

        with patch("team._http", side_effect=model) as call:
            conn = self.create(spec)
            with closing(self.room.connect()) as db, db:
                workspace.save_room(db, {"id":1, "project":1, "name":"실험", "members":["폴더봇"]}, {"폴더봇"})
                self.registry.set_main(db, {"room": 1, "id": conn["id"]})
            self.send("메인", "자료 확인")
            self.assertEqual(call.call_count, 3)
            self.assertIn("답변 완료", self.room.history()[-1]["reply"])

    def test_english_delegation_is_per_request_and_skips_a_missing_cli(self):
        self.room.codex = []
        (self.path / "book-club-42").mkdir()
        spec = {"kind": "openai", "url": "http://127.0.0.1:8080/v1/chat/completions",
                "model": "local", "structured_plans": True}
        prompts = []

        def model(config, request, token):
            system, user = request["messages"]
            data = json.loads(user["content"])
            if config.get("probe"):
                result = re.search(r"BOTZIP-[0-9a-f]+", data["instruction"])[0]
            else:
                prompts.append(system["content"])
                if "specialists" in data:
                    agents = request["response_format"]["json_schema"]["schema"]["properties"]["tasks"]
                    self.assertEqual(agents["items"]["properties"]["agent"]["enum"], ["폴더봇"])
                    result = json.dumps({"tasks": [{"agent": "폴더봇", "instruction": "List folders"}]})
                else:
                    self.assertNotIn("response_format", request)
                    self.assertEqual(data["outcomes"][0]["result"], {"count": 1, "names": ["book-club-42"]})
                    result = "Summary" if data["goal"] == "List folders" else "종합"
            return {"choices": [{"message": {"content": result}}]}

        with patch("team._http", side_effect=model):
            conn = self.create(spec)
            with closing(self.room.connect()) as db, db:
                self.registry.set_main(db, {"room": 1, "id": conn["id"]})
            self.room.send({"body": "@메인 List folders", "language": "en", "token": str(uuid4())})
            self.send("메인", "폴더 확인")
        english, korean = self.room.history()
        self.assertEqual((english.get("summary"), korean.get("summary")), ("Summary", "종합"))
        self.assertEqual(english["tasks"][0]["result"], "Top-level folders · 1\nbook-club-42")
        self.assertIn("최상위 폴더 1개\nbook-club-42", korean["reply"])
        self.assertIn("Task results", english["reply"])
        self.assertIn("전문가별 작업 결과", korean["reply"])
        self.assertIn("English", prompts[1])
        self.assertEqual(prompts[-2:], [team.PLAN, team.SYNTHESIZE])
