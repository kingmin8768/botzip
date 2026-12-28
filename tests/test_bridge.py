import concurrent.futures
from contextlib import closing
from email.message import Message
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import bridge
from hub import Handler
import knowledge


class BridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "db"
        self.owner, self.other = str(uuid4()), str(uuid4())
        self.db = self.connect()
        self.addCleanup(self.db.close)
        with self.db as db:
            bridge.install(db)
            db.execute("CREATE TABLE rooms(id INTEGER PRIMARY KEY, members TEXT)")
            db.execute("""CREATE TABLE turns(id INTEGER PRIMARY KEY, room_id INTEGER, body TEXT,
                       bot TEXT, status TEXT, reply TEXT DEFAULT '', parent INTEGER, evidence TEXT DEFAULT '[]',
                       relay_room INTEGER, deadline REAL)""")
            db.execute("CREATE TABLE connection_bots(name TEXT PRIMARY KEY COLLATE NOCASE, connection_id TEXT, role TEXT)")
            knowledge.install(db)
            db.executemany("INSERT INTO connection_bots VALUES (?,?,?)",
                           [("Writer", self.owner, "Draft"), ("Editor", self.owner, "Review"),
                            ("Other", self.other, "Translate")])
            db.executemany("INSERT INTO rooms VALUES (?,?)",
                           [(1, '["Writer","Editor","Other"]'), (2, '["Other","Writer Jr"]')])
            db.executemany("INSERT INTO turns(room_id,body,bot,status) VALUES (?,?,?,?)", [
                (1, "@Writer  Plan a trip", "Writer", "waiting_agent"),
                (1, "@Editor 확인해 줘", "Editor", "waiting_agent"),
                (1, "private", "Other", "waiting_agent"),
                (2, "room secret", "Writer", "waiting_agent"),
                (1, "native", "Writer", "done"),
                (1, "working", "Writer", "pending")])

    def connect(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def config(self, port=8765):
        with self.db as db:
            pair = bridge.pair(db, self.owner, port)
        return pair["config"]["mcpServers"]["botzip-" + self.owner]

    def call(self, token, op, payload):
        with closing(self.connect()) as db, db:
            return bridge.handle(db, token, op, payload)

    def test_setup_reissue_revoke(self):
        cfg = self.config()
        token = cfg["env"]["BOTZIP_BRIDGE_TOKEN"]
        self.assertRegex(token, r"^[0-9a-f]{64}$")
        self.assertEqual(cfg["command"], sys.executable)
        self.assertEqual(cfg["args"], [str(Path(bridge.__file__).with_name("bridge_stdio.py"))])
        self.assertEqual(bridge.state(self.db, self.owner), "awaiting_pair")
        self.assertEqual(self.db.execute("SELECT token_hash FROM bridge_agents").fetchone()[0],
                         hashlib.sha256(token.encode("ascii")).digest())
        fresh = self.config()["env"]["BOTZIP_BRIDGE_TOKEN"]
        self.assertNotEqual(token, fresh)
        for bad in (token, "x" * 64, None):
            with self.assertRaises(PermissionError):
                self.call(bad, "hello", {})
        self.assertEqual(self.call(fresh, "hello", {}), {"state": "paired"})
        self.assertEqual(bridge.state(self.db, self.owner), "paired")
        with self.assertRaises(bridge.BridgeError) as conflict:
            self.config()
        self.assertEqual(conflict.exception.status, 409)
        with self.db as db:
            bridge.revoke(db, self.owner)
        self.assertEqual(bridge.state(self.db, self.owner), "awaiting_pair")
        with self.assertRaises(PermissionError):
            self.call(fresh, "inbox", {})
        self.assertNotEqual(self.config()["env"]["BOTZIP_BRIDGE_TOKEN"], fresh)

    def test_external_bridge_cannot_deliver_work_owned_by_a_managed_relay(self):
        token = self.config()["env"]["BOTZIP_BRIDGE_TOKEN"]
        with self.db as db:
            db.execute("CREATE TABLE connections(id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO connections VALUES(?)", (self.owner,))
            db.execute("INSERT INTO managed_relays VALUES(1,?,'Writer',X'00','피클','sheets','sheet',NULL,NULL,0)",
                       (self.owner,))
            self.assertEqual(bridge.handle(db, token, "inbox", {}, exclude_managed=True)["items"], [])
            with self.assertRaises(bridge.BridgeError) as blocked:
                bridge.handle(db, token, "reply", {"turn": 1, "reply": "Duplicate"}, exclude_managed=True)
            self.assertEqual(blocked.exception.status, 404)
            self.assertEqual(bridge.handle(db, token, "inbox", {})["items"][0]["turn"], 1)

    def test_work_scope_and_replay(self):
        token = self.config()["env"]["BOTZIP_BRIDGE_TOKEN"]
        items = self.call(token, "inbox", {})["items"]
        self.assertEqual(items, [
            {"turn": 1, "address": "@Writer", "bot": "Writer", "role": "Draft", "text": "Plan a trip", "evidence": []},
            {"turn": 2, "address": "@Editor", "bot": "Editor", "role": "Review", "text": "확인해 줘", "evidence": []}])
        for turn in (3, 4, 5, 6, 999):
            with self.assertRaises(bridge.BridgeError) as denied:
                self.call(token, "reply", {"turn": turn, "reply": "answer"})
            self.assertEqual(denied.exception.status, 404)
        payload = {"turn": 1, "reply": "Bot → uses → SQLite"}
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda p: self.call(token, "reply", p), [payload, payload]))
        self.assertEqual(replies, [{"turn": 1, "status": "done"}] * 2)
        self.assertEqual(len(knowledge.facts(self.db, 1)), 1)
        with self.assertRaises(bridge.BridgeError) as different:
            self.call(token, "reply", {**payload, "reply": "another"})
        self.assertEqual(different.exception.status, 409)
        with self.db as db:
            db.execute("UPDATE rooms SET members=? WHERE id=1", ('["Editor"]',))
            db.execute("UPDATE connection_bots SET connection_id=? WHERE name='Editor'", (self.other,))
        self.assertEqual(self.call(token, "inbox", {}), {"items": []})
        for turn in (1, 2):
            with self.assertRaises(bridge.BridgeError) as denied:
                self.call(token, "reply", {**payload, "turn": turn})
            self.assertEqual(denied.exception.status, 404)

    def test_delegated_evidence_matches_room_snapshot(self):
        token = self.config()["env"]["BOTZIP_BRIDGE_TOKEN"]
        with self.db as db:
            lead = db.execute("""INSERT INTO turns(room_id,body,bot,status) VALUES
                              (1,'@메인 초안 준비','메인','pending')""").lastrowid
            task = db.execute("""INSERT INTO turns(room_id,body,bot,status,parent) VALUES
                              (1,'@Editor 초안 검토','Editor','waiting_agent',?)""", (lead,)).lastrowid
            for room, turn, field in [(1, lead, "SQLite"), (1, lead, r"C:\private\db"),
                                      (1, lead, token), (2, 4, "other room")]:
                knowledge.save(db, room, {"turn": turn, "source": "body", "subject": "tool",
                               "relation": "uses", "object": field})
            good, path, credential = knowledge.facts(db, 1)
            foreign, = knowledge.facts(db, 2)
            snapshot = [{**good, "secret": token}, path, credential, foreign]
            db.execute("UPDATE turns SET evidence=? WHERE id=?", (json.dumps(snapshot), task))
            db.execute("UPDATE facts SET object='new edit' WHERE id=?", (good["id"],))
        delegated = self.call(token, "inbox", {})["items"][-1]
        self.assertEqual(delegated, {"turn": task, "address": "@Editor", "bot": "Editor", "role": "Review",
                                     "text": "초안 검토", "evidence": [good]})
        with self.db as db:
            db.execute("UPDATE turns SET evidence=? WHERE id=?", (json.dumps([good] * 12), task))
        self.assertEqual(len(self.call(token, "inbox", {})["items"][-1]["evidence"]), knowledge.EVIDENCE_LIMIT)

    def test_limits_and_atomic_ingestion(self):
        token = self.config()["env"]["BOTZIP_BRIDGE_TOKEN"]
        for op, payload in (("hello", {"name": self.other}), ("inbox", {"room": True}), ("inbox", {"limit": 9}),
                            ("reply", {"turn": True, "reply": "a"}), ("reply", {"turn": 1, "reply": " "}),
                            ("reply", {"turn": 1, "reply": "a" * 4001}), ("reply", {"turn": 1, "reply": "\ud800"})):
            with self.assertRaises(bridge.BridgeError):
                self.call(token, op, payload)
        with patch("knowledge.ingest", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.call(token, "reply", {"turn": 1, "reply": "answer"})
        self.assertEqual(bridge.state(self.db, self.owner), "awaiting_pair")
        self.assertEqual(self.db.execute("SELECT status,reply FROM turns WHERE id=1").fetchone(),
                         ("waiting_agent", ""))
        self.assertEqual(self.db.execute("SELECT count(*) FROM bridge_replies").fetchone()[0], 0)
        with self.db as db:
            db.executemany("INSERT INTO turns(room_id,body,bot,status) VALUES (1,?,'Writer','waiting_agent')",
                           [("hello",)] * 12)
        self.assertEqual(len(self.call(token, "inbox", {})["items"]), 8)
        self.assertEqual(len(self.call(token, "inbox", {"limit": 1})["items"]), 1)

    def start_http(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.room = self
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_rejection_sends_error_before_a_bounded_read_of_late_body_bytes(self):
        for payload in (b"{}", b"x" * 100000, None):
            with self.subTest(size=len(payload) if payload else None):
                handler = Handler.__new__(Handler)
                handler.path = "/api/bridge/hello"
                handler.server = Mock(server_port=8000)
                handler.headers = Message()
                for name, value in {"Host": "127.0.0.1:8000", "Content-Type": "application/json",
                                    "Authorization": "Bearer fixture", "Content-Length": "999999"}.items():
                    handler.headers[name] = value
                handler.connection = Mock()
                stream = BytesIO(payload or b"")
                handler.rfile = stream if payload else Mock()
                if payload is None:
                    handler.rfile.read1.side_effect = TimeoutError
                handler.json = Mock(side_effect=lambda code, data: self.assertEqual(stream.tell(), 0))
                handler.do_POST()
                self.assertEqual(handler.json.call_args.args[0], 413)
                self.assertTrue(handler.close_connection)
                handler.connection.settimeout.assert_called_once()
                self.assertLessEqual(handler.connection.settimeout.call_args.args[0], 0.2)
                if payload:
                    self.assertGreaterEqual(stream.tell(), 2)
                    self.assertLessEqual(stream.tell(), 65536)

    def test_http_boundary(self):
        port = self.start_http()
        token = self.config(port)["env"]["BOTZIP_BRIDGE_TOKEN"]
        allowed = {"Content-Type": "application/json", "Authorization": "Bearer " + token}
        for extra, status in (({"Host": "external.test"}, 403), ({"Origin": ""}, 403),
                              ({"Origin": f"http://127.0.0.1:{port}"}, 403),
                              ({"Authorization": ""}, 403), ({"Authorization": "Bearer " + "0" * 64}, 401),
                              ({"Content-Type": "text/plain"}, 415),
                              ({"Content-Length": "999999"}, 413), ({}, 200)):
            with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
                conn.request("POST", "/api/bridge/hello", b"{}", {**allowed, **extra})
                response = conn.getresponse()
                self.assertEqual(response.status, status)
                self.assertNotIn(token, response.read().decode())

    def test_stdio_process_against_loopback(self):
        cfg = self.config(self.start_http())
        env = {**os.environ, **cfg["env"], "HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}
        init = {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25",
                "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}
        def run(messages):
            lines = "".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages)
            p = subprocess.run([cfg["command"], *cfg["args"]], env=env, input=lines.encode(),
                               capture_output=True, timeout=12, check=True)
            self.assertEqual(p.stderr, b"")
            return [json.loads(line) for line in p.stdout.splitlines()]

        self.assertEqual(run([init])[0]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(bridge.state(self.db, self.owner), "awaiting_pair")
        ready = {"method": "notifications/initialized"}
        self.assertEqual(len(run([init, ready])), 1)
        self.assertEqual(bridge.state(self.db, self.owner), "paired")
        def tool(request_id, name, arguments):
            return {"id": request_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        responses = run([init, ready, {"id": 2, "method": "tools/list"},
                         tool(3, "botzip_inbox", {"limit": 1}),
                         tool(4, "botzip_reply", {"turn": 1, "reply": "A → uses → B"}),
                         tool(5, "botzip_reply", {"turn": 4, "reply": "hidden"}),
                         tool(6, "shell", {})])
        self.assertEqual([r["id"] for r in responses], list(range(1, 7)))
        self.assertEqual([t["name"] for t in responses[1]["result"]["tools"]], ["botzip_inbox", "botzip_reply"])
        inbox = responses[2]["result"]
        self.assertEqual(inbox["structuredContent"]["items"][0]["address"], "@Writer")
        self.assertEqual(json.loads(inbox["content"][0]["text"]), inbox["structuredContent"])
        self.assertEqual(responses[3]["result"]["structuredContent"], {"turn": 1, "status": "done"})
        self.assertTrue(responses[4]["result"]["isError"])
        self.assertEqual(responses[5]["error"]["code"], -32602)
        self.assertEqual(knowledge.facts(self.db, 1)[0]["source"], "reply")


if __name__ == "__main__":
    unittest.main()
