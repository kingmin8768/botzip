import hashlib
import os
from pathlib import Path
import sqlite3
import unittest

import knowledge


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("""CREATE TABLE turns (
            id INTEGER PRIMARY KEY, room_id INTEGER, body TEXT, status TEXT, reply TEXT)""")
        knowledge.install(self.db)

    def turn(self, body="원문 메시지", room=1, status="done", reply=""):
        return self.db.execute("INSERT INTO turns(room_id,body,status,reply) VALUES (?,?,?,?)",
                               (room, body, status, reply)).lastrowid

    def test_declarations_and_provenance(self):
        body = ("검색봇은 SQLite를 사용합니다.\n"
                "검색봇 → 사용 → SQLite\nSQLite→형식→데이터베이스\n"
                "네 → 칸 → 은 → 무시\n빈 → → 필드\n"
                "````example\n코드 → 설명 → 무시\n```\n여기도 → 예시 → 무시\n````\n"
                "> 인용 → 예시 → 무시\n    들여쓰기 → 예시 → 무시")
        reply = "검색봇 → 사용 → SQLite"
        turn = self.turn(body, reply=reply)
        other = self.turn(body, room=2)
        ids = knowledge.ingest(self.db, 1, turn, "body", body)
        self.assertEqual(len(ids), 2)
        self.assertEqual(knowledge.ingest(self.db, 1, turn, "body", body), ids)
        self.assertEqual(len(knowledge.ingest(self.db, 1, turn, "reply", reply)), 1)
        knowledge.ingest(self.db, 2, other, "body", body)
        rows = knowledge.facts(self.db, 1)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], dict(id=ids[0], turn=turn, source="body", subject="검색봇",
                                       relation="사용", object="SQLite"))
        self.assertEqual([r["source"] for r in rows], ["body", "body", "reply"])
        self.assertEqual({r["turn"] for r in knowledge.facts(self.db, 2)}, {other})

    def test_save_edit_and_reject_invalid_sources(self):
        turn = self.turn("Plan uses SQL.", reply="완료")
        prose = dict(turn=turn, source="body", subject=" Plan ", relation=" uses ", object=" SQL ")
        self.assertEqual(knowledge.ingest(self.db, 1, turn, "body", "Plan uses SQL."), [])
        fact = knowledge.save(self.db, 1, prose)
        self.assertEqual(knowledge.save(self.db, 1, prose), fact)
        self.assertEqual(knowledge.save(self.db, 1, {**prose, "id": fact, "object": "SQLite"}), fact)
        self.assertEqual(knowledge.facts(self.db, 1), [dict(id=fact, turn=turn, source="body",
                             subject="Plan", relation="uses", object="SQLite")])
        foreign = self.turn(room=2)
        foreign_id = knowledge.save(self.db, 2, {**prose, "turn": foreign})
        for change in ({"room": 2}, {"turn": foreign}, {"id": foreign_id}, {"source": "other"},
                       {"id": fact, "source": "reply"}, {"turn": True}, {"turn": 2**63},
                       {"id": []}, {"object": " "}, {"relation": "x" * 161}, {"subject": None},
                       {"object": "foo\nbar"}, {"object": "\ud800"}, {"object": "a→b"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                knowledge.save(self.db, 1, {**prose, **change})
        for status, reply in (("pending", "작성 중"), ("error", "실패"), ("done", " ")):
            source_turn = self.turn(status=status, reply=reply)
            with self.assertRaises(ValueError):
                knowledge.save(self.db, 1, {**prose, "turn": source_turn, "source": "reply"})
            with self.assertRaises(ValueError):
                knowledge.ingest(self.db, 1, source_turn, "reply", reply)
        with self.assertRaises(ValueError):
            knowledge.ingest(self.db, 1, turn, "body", "Fake → says → this")
        with self.assertRaises(ValueError):
            knowledge.ingest(self.db, 1, foreign, "body", "원문 메시지")
        self.assertEqual(knowledge.facts(self.db, 2)[0]["id"], foreign_id)

    def test_retrieval_matches_entities_and_exactly_one_hop(self):
        text = ("Apple → uses → Engine\nEngine → reads → DB\nDB → holds → Files\n"
                "도구 → 소유자 → 민수\nBand → Apple → Solo")
        turn = self.turn(text)
        direct, neighbor, distant, korean, relation_only = knowledge.ingest(self.db, 1, turn, "body", text)
        other = self.turn(text, room=2)
        foreign = knowledge.ingest(self.db, 2, other, "body", text)[0]

        def found(question, pin=None):
            return [r["id"] for r in knowledge.retrieve(self.db, 1, question, pin)]

        self.assertEqual(found("Does APPLE work?"), [direct, neighbor])
        self.assertEqual(found("도구의 소유자는?"), [korean])
        self.assertEqual(found("pineapple"), [])
        self.assertEqual(found(""), [])
        self.assertEqual(found("", relation_only), [relation_only])
        self.assertEqual(found("다른 질문", {"id": distant, "subject": "다른 방"}), [distant, neighbor])
        self.assertEqual(found("Apple", korean)[0], korean)
        with self.assertRaises(ValueError):
            found("Apple", foreign)
        with self.assertRaises(ValueError):
            found("Apple", {"id": True})

    def test_bounded_results_keep_explicit_pin(self):
        text = "\n".join(f"Alpha → contains → Entity {i}" for i in range(30))
        turn = self.turn(text)
        ids = knowledge.ingest(self.db, 1, turn, "body", text)
        result = knowledge.retrieve(self.db, 1, "Alpha", ids[0])
        self.assertEqual(result[0]["id"], ids[0])
        self.assertEqual(len({r["id"] for r in result}), knowledge.EVIDENCE_LIMIT)

    def test_caller_can_roll_back_install_ingest_and_edit(self):
        self.db.execute("DROP TABLE facts")
        self.db.execute("BEGIN IMMEDIATE")
        text = "원본 → 관계 → 대상"
        turn = self.turn(text)
        knowledge.install(self.db)
        knowledge.install(self.db)
        fact, = knowledge.ingest(self.db, 1, turn, "body", text)
        knowledge.save(self.db, 1, dict(turn=turn, source="body", subject="수정", relation="관계",
                                        object="대상", id=fact))
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)
        self.assertIsNone(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='facts'").fetchone())

    def test_vendored_files_match_verified_npm_release(self):
        vendor = Path(__file__).parents[1] / "web" / "vendor"
        for filename, expected in {
            "PretendardVariable.woff2": "9599f12fd42fc0bce1cd50b47a0c022e108d7aa64dd0d1bb0ed44f3282d900b4",
            "Pretendard-LICENSE.txt": "b04538c9abec39a3db75108cf0af0fd9c77032fe8aa2cf38345b4d250e98e38e",
            "cytoscape.min.js": "71fa9ebec21a7ca2c40cff6aacc30d1f6464e363662ad4b2c197e1adc770cd94",
            "LICENSE": "eb319c6e6f233607f71e8e2f450391751883cfc0eeb3ca7ef574c13d1d9c2203",
        }.items():
            self.assertEqual(hashlib.sha256((vendor / filename).read_bytes()).hexdigest(), expected)


@unittest.skipUnless(os.getenv("BOTZIP_TEST_BROWSER") == "1", "opt-in Playwright Chromium test")
class CaptureDialogTest(unittest.TestCase):
    def test_codex_choices_preserve_manual_draft_until_selected_and_saved(self):
        from playwright.sync_api import expect, sync_playwright

        requests = []
        saves = []
        quote = "We kept the existing database for the next release."
        choices = [{"subject": "Release", "relation": "keeps", "object": "Database", "quote": quote},
                   {"subject": "Database", "relation": "used by", "object": "Release", "quote": quote}]
        replies = iter([(400, {"error": "코드봇을 초대하세요."}),
                       (200, {"suggestions": []}), (200, {"suggestions": choices})])

        def propose(route):
            requests.append((route.request.post_data_json, route.request.headers["x-botzip"]))
            status, body = next(replies)
            route.fulfill(status=status, json=body)

        def save(route):
            saves.append(route.request.post_data_json)
            route.fulfill(json={"id": 12})

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.route("http://botzip.test/", lambda route: route.fulfill(
                content_type="text/html", body="<!doctype html><html lang='ko'><body></body></html>"))
            page.route("**/api/fact-suggestions", propose)
            page.route("**/api/facts", save)
            page.goto("http://botzip.test/")
            page.add_script_tag(path=str(Path(__file__).parents[1] / "web/locale.js"))
            page.add_script_tag(path=str(Path(__file__).parents[1] / "web/graph.js"))
            page.evaluate("""text => BotzipGraph.capture({room:3, turn:{id:7, body:text},
                source:"body", onChange:() => document.title="saved"})""", quote)
            dialog = page.get_by_role("dialog")
            subject = dialog.get_by_label("주체")
            relation = dialog.get_by_label("관계", exact=True)
            request = dialog.get_by_role("button", name="Codex로 관계 제안받기")
            subject.fill("Manual draft")
            expect(request).to_have_accessible_description("아래 버튼을 누르면 선택한 메시지의 원문 발췌를 내 Codex 계정으로 보냅니다.")
            self.assertEqual(requests, [])
            request.click()
            expect(dialog.get_by_role("status")).to_have_text("코드봇을 초대하세요.")
            expect(subject).to_have_value("Manual draft")
            request.click()
            expect(dialog.get_by_role("status")).to_contain_text("제안할 관계를 찾지 못했습니다.")
            expect(subject).to_have_value("Manual draft")
            request.click()
            expect(dialog.locator("q")).to_have_text([quote, quote])
            expect(subject).to_have_value("Manual draft")
            dialog.get_by_role("button", name="Database → used by → Release", exact=False).press("Enter")
            expect(subject).to_have_value("Database")
            expect(relation).to_have_value("used by")
            expect(dialog.get_by_label("대상")).to_have_value("Release")
            self.assertEqual(saves, [])
            relation.fill("retained by")
            dialog.get_by_role("button", name="관계 저장").click()
            expect(page).to_have_title("saved")
            provenance = {"room": 3, "turn": 7, "source": "body"}
            self.assertEqual(requests, [(provenance, "1")] * 3)
            self.assertEqual(saves, [{**provenance, "subject": "Database", "relation": "retained by",
                                      "object": "Release"}])
            browser.close()


if __name__ == "__main__":
    unittest.main()
