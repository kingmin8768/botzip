import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from uuid import uuid4

from hub import Handler, Room, bind_hub, project_folders


class RoomTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.db = self.project / "test.sqlite3"
        self.room = Room(self.project, self.db)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.room = self.room
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            conn.request(method, path, None if data is None else json.dumps(data),
                         {"Content-Type": "application/json", "X-Botzip": "1", **(headers or {})})
            response = conn.getresponse()
            return response.status, json.load(response)
        finally:
            conn.close()

    def post(self, body, *, token=None, parent=None, headers=None, room=1, fact=None):
        return self.request("POST", "/api/messages", {"body": body, "token": token or str(uuid4()),
                            "parent": parent, "room": room, "fact": fact}, headers)

    def test_idle_poll_skips_serialization_but_another_writer_and_deadlines_are_visible(self):
        with bind_hub(0) as server:
            server.room = self.room
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()

            def poll(tag="", room=1):
                conn = HTTPConnection(*server.server_address, timeout=3)
                try:
                    conn.request("GET", f"/api/room?room={room}", headers={"If-None-Match": tag})
                    response = conn.getresponse()
                    return response.status, response.getheader("ETag"), response.read()
                finally:
                    conn.close()

            try:
                status, initial, data = poll()
                self.assertEqual(status, 200)
                self.assertTrue(initial)
                self.assertEqual(json.loads(data)["turns"], [])
                with patch.object(self.room, "history", wraps=self.room.history) as read:
                    self.assertEqual(poll(initial), (304, initial, b""))
                    read.assert_not_called()
                self.assertEqual(poll(initial, room=99)[0], 404)
                # An unavailable vault changes eligibility without a SQLite write.
                with patch("connections.WINDOWS_STORAGE", True), patch("connections._dpapi", side_effect=OSError):
                    with self.assertRaises(ValueError):
                        self.room.connections.key({"needs_secret": True, "secret": b"fixture"})
                status, changed, _ = poll(initial)
                self.assertEqual(status, 200)
                self.assertNotIn("fixture", changed)
                self.assertEqual(poll(changed)[0], 304)
                self.post("새 자료 → 출처 → 회의록")
                status, current, data = poll(initial)
                self.assertEqual(status, 200)
                self.assertNotEqual(initial, current)
                self.assertEqual(len(json.loads(data)["facts"]), 1)
                db = sqlite3.connect(self.db)
                try:
                    with db:
                        db.execute("UPDATE turns SET status='pending', deadline=9999999999")
                    self.assertEqual(poll(current)[:2], (200, None))
                    with db:
                        db.execute("UPDATE turns SET deadline=0")
                    status, _, data = poll()
                    self.assertEqual(json.loads(data)["turns"][0]["status"], "error")
                    # Expiry itself committed a write during the previous poll.
                    _, settled, _ = poll()
                    self.assertEqual(poll(settled)[0], 304)
                finally:
                    db.close()
            finally:
                server.shutdown()
                thread.join()

    def test_direct_room_routes_plain_messages_and_keeps_its_own_history(self):
        direct = {"project": 1, "name": "코드봇"}
        _, group = self.request("POST", "/api/rooms", {**direct, "name": "@코드봇"})
        status, opened = self.request("POST", "/api/direct", direct)
        self.assertEqual(status, 200, opened)
        room = opened["id"]
        self.assertEqual(self.request("POST", "/api/direct", direct), (200, opened))
        self.assertEqual(self.request("POST", "/api/direct", {**direct, "name": "메인"})[0], 400)
        self.assertEqual(self.request("POST", "/api/rooms", {
            **direct, "id": room, "members": ["폴더봇"]})[0], 400)
        self.assertEqual(self.request("POST", "/api/connections/main", {"room": room, "id": None})[0], 400)
        _, other = self.request("POST", "/api/projects", {
            "name": "다른 프로젝트", "primary": str(self.project)})
        status, other_room = self.request("POST", "/api/direct", {**direct, "project": other["id"]})
        self.assertEqual(status, 200, other_room)
        self.assertNotEqual(other_room["id"], room)
        self.post("단체방 → 참고 문서 → 단체 자료", room=group["id"])
        with patch("hub.ask_codex", return_value="개인 자료 → 작성자 → 봇") as codex:
            self.assertEqual(self.post("개인 질문", room=room)[0], 200)
            self.assertEqual(self.post("@메인 개인 자료를 알려줘", room=room)[0], 200)
            self.assertIn("개인 질문", codex.call_args.args[-1])
            self.assertIn("작성자", codex.call_args.args[-1])
            self.assertNotIn("단체 자료", codex.call_args.args[-1])
        restored = Room(self.project, self.db)
        self.assertEqual([(t["body"], t["bot"]) for t in restored.history(room)], [
            ("개인 질문", "코드봇"), ("@메인 개인 자료를 알려줘", "코드봇")])
        self.assertEqual(restored.history(other_room["id"]), [])
        rooms = self.request("GET", "/api/workspace")[1]["projects"][0]["rooms"]
        by_id = {item["id"]: item for item in rooms}
        self.assertIsNone(by_id[group["id"]]["direct"])
        self.assertEqual(by_id[room]["direct"], "코드봇")
        self.assertEqual(by_id[room]["members"], ["코드봇"])
        self.assertEqual(by_id[room]["preview"]["text"], "개인 자료 → 작성자 → 봇")

    def test_projects_room_isolation_and_graph_evidence(self):
        root = self.project / "priority"
        (root / "실행위치").mkdir(parents=True)
        ref = self.project / "참고"
        (ref / "설계문서").mkdir(parents=True)
        settings = {"name": "설계 작업실", "primary": str(root), "focus": "설계 검토", "reference": [str(ref)]}
        status, project = self.request("POST", "/api/projects", settings)
        self.assertEqual(status, 200, project)
        room = project["room"]
        status, other = self.request("POST", "/api/rooms", {"project": project["id"], "name": "배포"})
        self.assertEqual(status, 200, other)
        rooms = self.request("GET", "/api/workspace")[1]["projects"][-1]["rooms"]
        self.assertEqual([r["name"] for r in rooms], ["프로젝트 대화방", "배포"])
        self.assertEqual(self.request("POST", "/api/projects", {**settings, "trusted": [str(ref)]})[0], 400)
        self.post("@폴더봇 목록", room=room)
        self.assertIn("실행위치", self.room.history(room)[0]["reply"])
        self.assertIn("설계문서", self.room.history(room)[0]["reply"])
        _, memo = self.post("종달새 → 저장소 → 수정구슬", room=room)
        fact, = self.request("GET", f"/api/room?room={room}")[1]["facts"]
        self.assertEqual(fact["turn"], memo["id"])
        token = str(uuid4())
        with patch("hub.ask_codex", return_value="검토했습니다.") as call:
            self.assertEqual(self.post("@코드봇 종달새의 저장소는?", room=room, token=token)[0], 200)
            self.assertEqual(call.call_args.args[1], root.resolve())
            self.assertIn("수정구슬", call.call_args.args[2])
            self.assertIn("설계 검토", call.call_args.args[2])
            self.assertEqual(self.post("@코드봇 종달새의 저장소는?", room=other["id"], token=token)[0], 409)
            self.assertEqual(self.post("@코드봇 알려줘", room=other["id"], fact=fact["id"])[0], 400)
            self.assertEqual(self.post("@코드봇 전달", room=other["id"], parent=memo["id"])[0], 400)
            self.assertEqual(self.post("@코드봇 종달새의 저장소는?", room=other["id"])[0], 200)
            self.assertNotIn("수정구슬", call.call_args.args[2])
        self.assertEqual(self.room.history(room)[-1]["evidence"][0]["turn"], memo["id"])
        self.assertEqual(self.room.history(other["id"])[-1]["evidence"], [])
        self.assertEqual(self.room.history(), [])
        self.assertEqual(Room(self.project, self.db).history(room), self.room.history(room))

    def test_folder_details_keep_display_text_and_omit_absolute_paths(self):
        trusted = self.project / "docs"
        (trusted / "one, two").mkdir(parents=True)
        (self.project / ".hidden").mkdir()
        project = {"primary": self.project, "trusted": [trusted], "reference": [self.project / "absent"]}
        details = {}
        text = project_folders(project, english=True, details=details)
        self.assertEqual(text, project_folders(project, english=True))
        self.assertIn("Top-level folders · 1\ndocs", text)
        self.assertEqual(details, {"count": 1, "names": ["docs"],
                                   "trusted": [{"folder": "docs", "count": 1, "names": ["one, two"]}],
                                   "reference": [{"folder": "absent", "error": "Unable to read folder"}]})

    def test_room_invites_apply_to_direct_and_main(self):
        _, room = self.request("POST", "/api/rooms", {"project": 1, "name": "파일팀", "members": ["폴더봇"]})
        self.assertEqual(self.post("@코드봇 질문", room=room["id"])[0], 400)
        self.assertEqual(self.post("@폴더봇 목록", room=room["id"])[0], 200)
        def plan(question, context, codex, folder, progress, *, allowed, folder_data):
            self.assertEqual(allowed, ["폴더봇"])
            self.assertEqual(folder_data, {})
            progress("폴더봇", question, "running", "")
            result = folder()
            self.assertEqual(folder_data, {"count": 0, "names": []})
            progress("폴더봇", question, "done", result)
            return result
        with patch.object(self.room.team, "run", side_effect=plan):
            self.assertEqual(self.post("@메인 폴더를 조사해 줘", room=room["id"])[0], 200)
        self.assertEqual(self.room.history(room["id"])[-1]["tasks"][0]["status"], "done")
        self.assertEqual(self.request("POST", "/api/rooms", {"id": room["id"], "project": 1,
                                    "name": "빈 방", "members": []})[0], 200)
        self.assertEqual(self.post("@메인 지금 해줘", room=room["id"])[0], 400)

    def test_suggestions_require_room_source_and_verbatim_evidence(self):
        statement = "설계팀은 메모를 SQLite에 보관하기로 결정했다."
        _, memo = self.post(statement)
        request = {"room": 1, "turn": memo["id"], "source": "body"}
        api = "/api/fact-suggestions"
        good = {"subject": "메모", "relation": "저장소", "object": "SQLite", "quote": "메모를 SQLite에 보관"}
        with patch("hub.ask_codex", return_value=json.dumps({"suggestions": [
                good, {**good, "quote": "프로젝트에 없는 인용"}]})) as model:
            self.assertEqual(self.request("POST", api, request), (200, {"suggestions": [good]}))
            self.assertIn(statement, model.call_args.args[-1])
            self.assertNotEqual(self.project, model.call_args.args[1])
            self.assertEqual(self.request("GET", "/api/room")[1]["facts"], [])
            _, other = self.request("POST", "/api/rooms", {"project": 1, "name": "별도"})
            self.assertEqual(self.request("POST", api, {**request, "room":other["id"]})[0], 400)
            self.assertEqual(self.request("POST", api, {**request, "source":"reply"})[0], 400)
            model.assert_called_once()

    def test_legacy_db_migrates_once(self):
        legacy = self.project / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.execute("""CREATE TABLE turns(id INTEGER PRIMARY KEY, token TEXT UNIQUE, body TEXT,
                       bot TEXT, parent INTEGER, created INTEGER, status TEXT, reply TEXT)""")
            db.execute("INSERT INTO turns VALUES(37,?,'이전 메모','','',7,'done','')", (str(uuid4()),))
        db.close()
        for _ in range(2):
            restored = Room(self.project, legacy)
            old, = restored.history(1)
            self.assertEqual((old["id"], old["body"]), (37, "이전 메모"))
            with restored.connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM rooms").fetchone()[0], 1)
            conn.close()

    def legacy_team_db(self):
        db = sqlite3.connect(self.project / "previous.sqlite3")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE rooms(id INTEGER PRIMARY KEY, project_id INTEGER, name TEXT, focus TEXT,
                members TEXT NOT NULL DEFAULT '["폴더봇","이전봇"]', direct TEXT, UNIQUE(project_id,name));
            INSERT INTO rooms VALUES(1,1,'기획','', '["폴더봇","이전봇","이전봇2"]', NULL);
            INSERT INTO rooms VALUES(2,1,'@이전봇','', '["이전봇"]', '이전봇');
            INSERT INTO rooms VALUES(3,1,'@코드봇','', '[]', NULL);
            CREATE TABLE turns(id INTEGER PRIMARY KEY, token TEXT UNIQUE, body TEXT, bot TEXT,
                parent INTEGER, created INTEGER, status TEXT, reply TEXT, room_id INTEGER);
            INSERT INTO turns VALUES(1,'first','@이전봇 요청','이전봇',NULL,1,'done','',1);
            INSERT INTO turns VALUES(2,'next','@다른봇 개인 질문','이전봇',NULL,2,'done','답변',2);
            CREATE TABLE tasks(turn INTEGER, agent TEXT, instruction TEXT, status TEXT,
                result TEXT, PRIMARY KEY(turn,agent));
            INSERT INTO tasks VALUES(1,'이전봇','검토','done','확인');
        """)
        return db

    def test_builtin_rename_keeps_direct_room_and_original_messages(self):
        db = self.legacy_team_db()
        for _ in range(2):
            restored = Room(self.project, self.project / "previous.sqlite3")
            self.server.room = restored
            rooms = self.request("GET", "/api/workspace")[1]["projects"][0]["rooms"]
            self.assertEqual(rooms[0]["members"], ["폴더봇", "코드봇", "이전봇2"])
            self.assertEqual(rooms[0]["preview"]["text"], "@코드봇 요청")
            self.assertEqual(rooms[1]["preview"]["author"], "코드봇")
            self.assertEqual(rooms[2]["members"], [])
            self.assertEqual(self.request("POST", "/api/direct", {"project": 1, "name": "코드봇"}),
                             (200, {"id": 2}))
            self.assertEqual(restored.history(2)[0]["body"], "@다른봇 개인 질문")
            self.assertEqual(restored.history()[0]["body"], "@코드봇 요청")
            self.assertEqual(restored.history()[0]["tasks"][0]["agent"], "코드봇")
            self.assertEqual(db.execute("SELECT body FROM turns WHERE id=1").fetchone()[0], "@이전봇 요청")
        self.request("POST", "/api/projects", {"name": "추가", "primary": str(self.project)})
        new = self.request("GET", "/api/workspace")[1]["projects"][1]
        self.assertEqual(new["rooms"][0]["members"], ["폴더봇", "코드봇"])

    def test_builtin_rename_does_not_merge_an_existing_direct_room(self):
        db = self.legacy_team_db()
        with db:
            db.execute("""UPDATE rooms SET direct='코드봇', members='["코드봇"]' WHERE id=3""")
        with self.assertRaisesRegex(ValueError, "코드봇"):
            Room(self.project, self.project / "previous.sqlite3")
        self.assertEqual(db.execute("SELECT direct FROM rooms WHERE id=2").fetchone()[0], "이전봇")
        self.assertEqual(db.execute("SELECT bot FROM turns WHERE id=2").fetchone()[0], "이전봇")

    def test_folder_roundtrip_forward_and_restart(self):
        (self.project / "자료").mkdir()
        (self.project / ".private").mkdir()
        self.assertEqual(self.post("@폴더봇 목록"), (200, {"id": 1}))
        self.assertEqual(self.room.history()[0]["reply"], "최상위 폴더 1개\n자료")
        token = str(uuid4())
        with patch("hub.ask_codex", return_value="자료 폴더가 있습니다.") as adapter:
            request = "@코드봇 설명해 줘"
            self.assertEqual(self.post(request, parent=1, token=token), (200, {"id": 2}))
            self.assertEqual(self.post(request, parent=1, token=token), (200, {"id": 2}))
            adapter.assert_called_once()
            self.assertIn("자료", adapter.call_args.args[-1])
            self.assertIn("설명해 줘", adapter.call_args.args[-1])
            self.assertEqual(self.post("다른 요청", token=token)[0], 409)
        rows = Room(self.project, self.db).history()
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[1]["parent"], rows[1]["reply"]), (1, "자료 폴더가 있습니다."))

    def test_local_boundary_and_invalid_requests(self):
        for headers in ({"Origin": "http://other.invalid"}, {"Host": "other.invalid"},
                        {"Content-Type": "text/plain"}, {"X-Botzip": ""}):
            self.assertIn(self.post("테스트", headers=headers)[0], (403, 415))
        for body in (None, "", "@", "@폴더봇", "@없는봇 요청", "a" * 4001):
            self.assertEqual(self.post(body)[0], 400)
        self.assertEqual(self.post("@코드봇 전달", parent=5)[0], 400)
        self.assertEqual(self.room.history(), [])
        self.assertEqual(self.post("나의 메모")[0], 200)
        self.assertEqual(self.room.history()[0]["bot"], "")

    def test_missing_cli(self):
        self.room.codex = []
        self.assertEqual(self.post("@코드봇 질문")[0], 200)
        row = self.room.history()[0]
        self.assertEqual(row["status"], "error")
        self.assertIn("codex login", row["reply"])

    def test_concurrent_retry(self):
        token = str(uuid4())
        started, release = threading.Event(), threading.Event()

        def answer(*_):
            started.set()
            release.wait(5)
            return "응답"

        with patch("hub.ask_codex", side_effect=answer) as adapter:
            worker = threading.Thread(target=self.post, args=("@코드봇 질문",), kwargs={"token": token})
            worker.start()
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.post("@코드봇 질문", token=token), (200, {"id": 1}))
                self.assertEqual(self.post("@코드봇 다음")[0], 429)
            finally:
                release.set()
                worker.join()
            adapter.assert_called_once()
        self.assertEqual(self.room.history()[0]["status"], "done")

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_CODEX") == "1", "실제 Codex 사용은 선택 사항")
    def test_live_main_assigns_and_returns_folder_result(self):
        marker = "cedar-" + uuid4().hex[:10]
        (self.project / marker).mkdir()
        _, room = self.request("POST", "/api/rooms", {"project": 1, "name": "조사", "members": ["폴더봇"]})
        self.post("@메인 폴더봇에게 현재 작업 폴더 목록 확인을 맡기고 결과를 알려줘.", room=room["id"])
        row, = self.room.history(room["id"])
        self.assertEqual(row["status"], "done", row["reply"])
        step, = row["tasks"]
        self.assertEqual((step["agent"], step["status"]), ("폴더봇", "done"))
        self.assertIn(marker, step["result"])
        self.assertIn(marker, row["reply"])
        self.assertNotIn("종합 실패", row["reply"])

    @unittest.skipUnless(os.getenv("BOTZIP_TEST_CODEX") == "1", "실제 Codex 사용은 선택 사항")
    def test_live_codex_reads_project(self):
        name = "maple-" + uuid4().hex[:12]
        (self.project / name).mkdir()
        self.post("@코드봇 현재 작업 디렉터리 안의 하위 디렉터리 이름을 직접 조회해 주세요. "
                  "maple- 로 시작하는 디렉터리가 하나 있습니다. 그 전체 이름만 출력하세요.")
        row = self.room.history()[0]
        self.assertEqual(row["status"], "done", row["reply"])
        self.assertIn(name, row["reply"])


if __name__ == "__main__":
    unittest.main()
