"""A comparison is one explicit, repeat-safe message with independent results."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from hub import Handler, Problem, Room, bind_hub
import knowledge
import team
import workspace


class CompareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.config = self.path / "team.json"
        self.config.write_text(json.dumps({"specialists": [
            {"kind": "http", "name": name, "role": "검토", "url": "http://127.0.0.1:1/ask"}
            for name in ["첫봇", "두봇", "미초대봇"]]}), encoding="utf-8")
        self.room = Room(self.path, self.path / "db", self.config)
        self.room.codex = []
        with closing(self.room.connect()) as db, db:
            workspace.save_room(db, {"id": 1, "project": 1, "name": "테스트", "focus": "공개 금지",
                                     "members": ["첫봇", "두봇"]}, {"첫봇", "두봇"})
            self.dm = workspace.open_direct(db, {"project": 1, "name": "첫봇"}, {"첫봇"})["id"]

    def message(self, names, body="질문", **extra):
        return {"room": 1, "body": body, "token": str(uuid4()), "compare": names, **extra}

    def test_local_tools_use_the_actual_message_without_network_or_auto_capture(self):
        text = ("독서 모임 → 날짜 → 토요일\n- [ ] 초대하기\n* [x] 끝\nTODO: 안내장\n"
                "할 일: 초대하기\n[준비](https://example.org/book_(club)), https://example.org/book_(club).\n"
                "<http://example.com/자료>  😄")
        data = self.message(["할 일 정리", "링크 모음", "글자 통계"], text)
        with patch("team._http") as http, patch("hub.ask_codex") as codex:
            turn_id = self.room.send(data)
            self.assertEqual(self.room.send(data), turn_id)
            http.assert_not_called()
            codex.assert_not_called()
        reopened = Room(self.path, self.room.database, self.config)
        turn, = reopened.history()
        self.assertTrue(turn["compare"])
        self.assertEqual(turn["status"], "done")
        self.assertEqual(turn["body"], text)
        self.assertEqual([t["agent"] for t in turn["tasks"]], data["compare"])
        todo, links, count = [t["result"] for t in turn["tasks"]]
        self.assertEqual(todo, "- [ ] 초대하기\n- [ ] 안내장")
        self.assertEqual(links, "https://example.org/book_(club)\nhttp://example.com/자료")
        self.assertIn(f"{len(text)}자", count)
        self.assertEqual(reopened.history(self.dm), [])
        with closing(reopened.connect()) as db:
            self.assertFalse(knowledge.facts(db, 1))

    def test_empty_and_completed_work_is_not_invented(self):
        self.room.send(self.message(["할 일 정리", "링크 모음"], "- [X] 보냈음\n제목만\njavascript:alert(1)"))
        tasks = self.room.history()[0]["tasks"]
        self.assertIn("없어요", tasks[0]["result"])
        self.assertIn("없어요", tasks[1]["result"])
        self.assertNotIn("보냈음", tasks[0]["result"])

    def test_team_summary_omits_only_the_exact_evidence_block(self):
        report = "전문가별 작업 결과\n**완료**"
        plan = json.dumps({"tasks": [{"agent": "첫봇", "instruction": "확인"}]})
        with patch.object(team.Team, "_coordinate", side_effect=[plan, report]), \
                patch("team._http", return_value={"reply": "상세 결과"}):
            self.room.send({"room": 1, "body": "@메인 확인", "token": str(uuid4())})
        turn, = self.room.history()
        self.assertEqual(turn["summary"], report)
        self.assertIn("상세 결과", turn["reply"])
        self.assertEqual(turn["tasks"][0]["result"], "상세 결과")
        with closing(self.room.connect()) as db, db:
            db.execute("UPDATE turns SET reply=reply || '추가 내용'")
        self.assertNotIn("summary", self.room.history()[0])

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_reply_formatting_treats_html_as_text_and_keeps_the_original_for_copy(self):
        from playwright.sync_api import expect, sync_playwright

        plan = json.dumps({"tasks": [{"agent": "첫봇", "instruction": "확인"}]})
        report = "**요약** `example` <img src=x>\n```html\n**raw** <svg>\n```"
        with patch.object(team.Team, "_coordinate", side_effect=[plan, report]), \
                patch("team._http", return_value={"reply": "상세 결과"}):
            self.room.send({"room": 1, "body": "@메인 확인", "token": str(uuid4())})
        with bind_hub(0) as server, sync_playwright() as pw:
            server.room = self.room
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 320, "height": 720})
                page.add_init_script("Object.defineProperty(navigator, 'clipboard', {value: "
                                     "{writeText: async text => {window.copied = text}}})")
                page.goto(f"http://127.0.0.1:{server.server_port}/?room=1")
                bubble = page.locator(".reply > div > p")
                expect(bubble.locator("strong")).to_have_text("요약")
                expect(bubble.locator("code")).to_have_text(["example", "**raw** <svg>"])
                expect(bubble).to_contain_text("<img src=x>")
                expect(bubble.locator("img,svg")).to_have_count(0)
                self.assertEqual(page.locator(".reply").inner_text().count("상세 결과"), 1)
                page.get_by_role("button", name="답변 복사", exact=True).click()
                self.assertEqual(page.evaluate("window.copied"), self.room.history()[0]["reply"])
                browser.close()
            finally:
                server.shutdown()

    def test_english_tool_output_is_generated_for_this_message_only(self):
        tools = ["할 일 정리", "링크 모음", "글자 통계"]
        for options in ({"language": "en"}, {}):
            self.room.send(self.message(tools, "Read this", **options))
        first, second = self.room.history()
        self.assertIn("No open tasks", first["tasks"][0]["result"])
        self.assertIn("No web links", first["tasks"][1]["result"])
        self.assertIn("9 characters", first["tasks"][2]["result"])
        self.assertIn("9자", second["tasks"][2]["result"])

    def test_invited_http_bot_receives_only_the_explicit_message(self):
        from examples.word_count import WordCount

        with ThreadingHTTPServer(("127.0.0.1", 0), WordCount) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                registry = self.room.connections
                spec = {"kind": "http", "url": f"http://127.0.0.1:{server.server_port}/ask"}
                result = registry.connect({"room": 1, "label": "예제", "spec": spec}, 8765)
                with closing(self.room.connect()) as db, db:
                    registry.invite(db, {"room": 1, "connection": result["id"], "name": "글자봇", "role": "길이"},
                                    {"첫봇", "두봇"}, True)
                self.room.send({"room": 1, "body": "@글자봇 이전 질문", "token": str(uuid4())})
                with patch.object(registry, "invoke", wraps=registry.invoke) as invoke:
                    self.room.send(self.message(["글자봇", "링크 모음"], "내 문장"))
                    self.assertEqual(invoke.call_args.args[1:3], ("내 문장", ""))
                task = self.room.history()[-1]["tasks"][0]
                self.assertEqual(task["result"], "공백 포함 4자 · 2어절")
            finally:
                server.shutdown()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_first_mention_waits_for_the_composer_to_be_ready(self):
        from playwright.sync_api import expect, sync_playwright

        with bind_hub(0) as server, sync_playwright() as pw:
            server.room = self.room
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.route("**/app.js", lambda route: route.fulfill(body="", content_type="text/javascript"), times=1)
                page.goto(f"http://127.0.0.1:{server.server_port}/?room=1")
                message = page.locator("#body")
                expect(message).to_be_visible()
                self.assertFalse(message.is_editable())
                self.assertEqual(page.locator("#mentions button:enabled").count(), 0)
                page.reload(wait_until="commit")
                message.fill("@lead", timeout=5000)
                message.press("Enter")
                expect(message).to_have_value("@메인 ")
                expect(page.locator("#pick-team")).to_be_enabled()
                self.assertEqual(self.room.history(), [])
            finally:
                browser.close()
                server.shutdown()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_english_is_opt_in_and_never_translates_drafts_or_saved_messages(self):
        from playwright.sync_api import expect, sync_playwright

        with bind_hub(0) as server, sync_playwright() as pw:
            server.room = self.room
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch()
                page = browser.new_page(locale="en-US")
                page.set_default_timeout(4500)
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url + "/?room=1")
                expect(page.locator("html")).to_have_attribute("lang", "ko")
                message = page.locator("#body")
                choices = page.locator("#mention-list")
                await_choice = choices.locator('[aria-selected="true"]')
                message.fill("@")
                expect(choices.locator('[role="option"]')).to_have_count(3)
                expect(choices).not_to_contain_text("미초대봇")
                message.press("ArrowDown")
                expect(await_choice).to_contain_text("첫봇")
                message.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
                expect(message).to_have_value("@")
                message.press("Enter")
                expect(message).to_have_value("@첫봇 ")
                expect(choices).to_be_hidden()
                expect(page.locator("#send")).to_be_disabled()
                message.fill("@두")
                choices.get_by_role("option").click()
                expect(message).to_have_value("@두봇 ")
                message.fill("@lead")
                expect(await_choice).to_contain_text("메인")
                message.press("Escape")
                expect(choices).to_be_hidden()
                expect(message).to_have_value("@lead")
                self.assertEqual(self.room.history(), [])
                page.goto(url + "/?room=" + str(self.dm))
                message.fill("@")
                expect(choices).to_be_hidden()
                page.goto(url + "/?room=1")
                page.locator("#body").fill("프로젝트 설정")
                page.get_by_role("button", name="English", exact=True).click()
                expect(page.locator("#body")).to_have_value("프로젝트 설정")
                expect(page.locator("html")).to_have_attribute("lang", "en")
                page.set_viewport_size({"width": 320, "height": 640})
                self.assertTrue(page.locator(".views a").evaluate_all(
                    "tabs => tabs.every(t => t.offsetHeight <= 48 && t.scrollWidth <= t.clientWidth)"))
                page.set_viewport_size({"width": 1280, "height": 800})
                page.locator("#body").fill("")
                page.get_by_role("button", name="Organize book club notes").click()
                expect(page.locator("#body")).to_have_value(re.compile("Book club"))
                page.get_by_role("button", name="Send message").click()
                expect(page.locator(".answer").first).to_contain_text("To-do list")
                expect(page.locator(".answer").last).to_contain_text("Links")
                page.locator("#body").fill("프로젝트 설정")
                page.locator("#send").click()
                expect(page.locator(".bubble").last).to_have_text("프로젝트 설정")
                page.goto(url + "/connect?room=1")
                expect(page.locator("#page-title")).to_have_text("Add connection")
                page.get_by_role("button", name="Ollama").click()
                expect(page.locator("#list-models")).to_have_text("List models on this PC")
                page.goto(url + "/?room=1")
                expect(page.locator(".bubble").last).to_have_text("프로젝트 설정")
                page.get_by_role("button", name="한국어", exact=True).click()
                expect(page.locator(".answer").first).to_contain_text("할 일 정리")
                self.assertEqual(len(self.room.history()), 2)
                browser.close()
            finally:
                server.shutdown()

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
    def test_edit_compare_save_and_repeat_from_a_small_screen(self):
        from playwright.sync_api import expect, sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, sync_playwright() as pw:
            server.room = self.room
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch()
                page = browser.new_page(viewport={"width": 320, "height": 700})
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{server.server_port}/?room=1")
                page.locator("#try-compare").click(timeout=4000)
                expect(page.locator("#codex-note")).to_contain_text("이 PC")
                self.assertEqual(self.room.history(), [])
                page.locator("#body").fill("@")
                expect(page.locator("#mention-list")).to_be_hidden()
                expect(page.locator("#send")).to_be_enabled()
                text = "할 일: 직접 바꾸기\n참고 https://example.org/test\n<img onerror=alert(1)>"
                page.locator("#body").fill(text)
                page.locator("#send").click()
                cards = page.locator(".comparison .answer")
                expect(cards).to_have_count(2)
                expect(cards.first).to_contain_text("직접 바꾸기")
                expect(cards.last).to_contain_text("https://example.org/test")
                self.assertEqual(page.locator(".bubble img").count(), 0)
                with page.expect_download() as download:
                    page.get_by_role("button", name="Markdown 저장").click()
                note = download.value.path().read_text(encoding="utf-8")
                self.assertIn("직접 바꾸기", note)
                self.assertIn("https://example.org/test", note)
                self.assertIn("\n    <img onerror", note)
                page.reload()
                page.get_by_role("button", name="다시 묻기").click()
                expect(page.locator("#body")).to_have_value(text)
                page.locator("#pick-compare").click()
                inputs = page.locator("#compare-dialog input")
                inputs.first.uncheck()
                expect(page.locator("#use-compare")).to_be_disabled()
                inputs.nth(2).check()
                inputs.nth(3).check()
                expect(page.locator("#compare-notice")).to_contain_text("전송")
                page.keyboard.press("Escape")
                expect(page.locator("#codex-note")).to_contain_text("이 PC")
                page.locator("#cancel").click()
                expect(page.locator("#body")).to_have_value(text)
                self.assertEqual(len(self.room.history()), 1)
                for width in (320, 390, 768, 1280):
                    page.set_viewport_size({"width": width, "height": 780})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertEqual(errors, [])
                browser.close()
            finally:
                server.shutdown()

    def test_parallel_results_stay_in_request_order_even_on_partial_failure(self):
        barrier = threading.Barrier(2, timeout=4)
        calls = []

        def answer(spec, payload):
            calls.append(payload)
            barrier.wait()
            if spec["name"] == "첫봇":
                raise team.TeamError("응답 실패")
            return {"reply": "둘째의 답"}

        data = self.message(["첫봇", "두봇"], "@메인 원문")
        with patch("team._http", side_effect=answer), patch.object(team.Team, "_coordinate") as lead:
            self.room.send(data)
            self.room.send(data)
            lead.assert_not_called()
        self.assertCountEqual(calls, [{"agent": name, "instruction": "@메인 원문", "context": ""}
                                      for name in data["compare"]])
        turn, = self.room.history()
        self.assertEqual(turn["status"], "done")
        self.assertEqual([(t["agent"], t["status"], t["result"]) for t in turn["tasks"]],
                         [("첫봇", "error", "응답 실패"), ("두봇", "done", "둘째의 답")])

    def test_same_bot_cannot_be_called_twice_by_overlapping_direct_and_group_requests(self):
        direct = {"room": 1, "body": "@첫봇 확인", "token": str(uuid4())}
        compare = self.message(["첫봇", "링크 모음"])
        for first, second in ((direct, compare), (compare, direct)):
            first = dict(first, token=str(uuid4()))
            entered, release = threading.Event(), threading.Event()

            def answer(*args):
                entered.set()
                release.wait(5)
                return {"reply": "완료"}

            with patch("team._http", side_effect=answer) as http, ThreadPoolExecutor(1) as pool:
                job = pool.submit(self.room.send, first)
                try:
                    self.assertTrue(entered.wait(2))
                    self.room.send(first)  # Retrying the same token is always safe.
                    with self.assertRaises(Problem) as error:
                        self.room.send(second)
                    self.assertEqual(error.exception.status, 429)
                finally:
                    release.set()
                self.assertEqual(job.result(), self.room.send(first))
                http.assert_called_once()

    def test_late_results_do_not_reopen_or_replace_a_timed_out_turn(self):
        for read_first in (True, False):
            turn = self.room.send(self.message(["할 일 정리", "링크 모음"]))
            with closing(self.room.connect()) as db, db:
                db.execute("UPDATE turns SET status='pending', deadline=0, reply='' WHERE id=?", (turn,))
                db.execute("UPDATE tasks SET status='running', result='' WHERE turn=?", (turn,))
            if read_first:
                self.room.history()
            self.room.progress(turn, "할 일 정리", "", "done", "늦은 답")
            self.room.progress(turn, "두봇", "", "running", "")
            self.room.finish(turn, 1, "done", "늦은 종합")
            saved = self.room.history()[-1]
            self.assertEqual(saved["status"], "error")
            self.assertEqual([t["status"] for t in saved["tasks"]], ["error", "error"])
            self.assertNotIn("늦은", str(saved))

    def test_token_binds_route_and_order(self):
        data = self.message(["글자 통계", "링크 모음"])
        plain = {k: v for k, v in data.items() if k != "compare"}
        self.room.send(data)
        for request in [plain, {**data, "compare": data["compare"][::-1]}]:
            with self.assertRaises(Problem) as error:
                self.room.send(request)
            self.assertEqual(error.exception.status, 409)
        self.room.send({**plain, "token": (token := str(uuid4()))})
        with self.assertRaises(Problem) as error:
            self.room.send({**data, "token": token})
        self.assertEqual(error.exception.status, 409)

    def test_malformed_uninvited_and_direct_requests_never_dispatch(self):
        pair = ["할 일 정리", "첫봇"]
        cases = [self.message(value) for value in (None, {}, "첫봇", [], ["첫봇"], ["첫봇", "첫봇"],
                 ["첫봇", {}], ["첫봇", "미초대봇"], ["메인", "첫봇"], ["첫봇", "코드봇"],
                 ["첫봇", "두봇", "할 일 정리", "글자 통계", "링크 모음"])]
        cases.extend([self.message(pair, room=self.dm), self.message(pair, fact=10), self.message(pair, parent=9)])
        with patch("team._http") as http:
            for request in cases:
                with self.subTest(request=request), self.assertRaises(Problem) as error:
                    self.room.send(request)
                self.assertEqual(error.exception.status, 400)
            http.assert_not_called()
        self.assertEqual(self.room.history(), [])
        self.assertEqual(self.room.history(self.dm), [])
