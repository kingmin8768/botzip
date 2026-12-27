from argparse import Namespace
from contextlib import closing
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import agent_relay
from bridge_stdio import Session
from hub import Handler, Room
import workspace


class RelayTest(unittest.TestCase):
    def test_sheet_roundtrip_is_idempotent_and_confined_to_the_selected_room(self):
        with TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            path = Path(temp)
            hub = server.room = Room(path, path / "hub.sqlite3")
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                connection = hub.connections.connect(
                    {"room":1, "label":"외부 에이전트", "spec":{"kind":"paired"}}, server.server_port)
                token = next(iter(connection["config"]["mcpServers"].values()))["env"]["BOTZIP_BRIDGE_TOKEN"]
                pair = Session(server.server_port, token)
                pair.post("hello", {})
                with closing(hub.connect()) as db, db:
                    hub.connections.invite(db, {"room":1, "connection":connection["id"],
                        "name":"피클", "role":"테스트"}, set(), True)
                    direct = workspace.open_direct(db, {"project":1, "name":"피클"}, {"피클"})["id"]
                hub.send({"room":1, "token":str(uuid4()), "body":"@피클 이 방의 내용은 전송하지 마"})
                turn = hub.send({"room":direct, "token":str(uuid4()), "body":"=읽어서 답해 주세요"})

                sheet = Mock()
                sheet.read.return_value = {}
                with closing(agent_relay.locks(path / "relay.sqlite3")) as state:
                    run = agent_relay.Worker(pair, state, direct, agent_relay.SheetAgent(sheet))
                    run.tick()
                    run.tick()
                    sheet.append.assert_called_once()
                    reference, request = sheet.append.call_args.args
                    self.assertEqual(request, "=읽어서 답해 주세요")
                    sheet.read.return_value = {reference: ("done", "실제 응답을 대체하는 테스트 값")}
                    run.tick()
                    self.assertEqual(hub.history(direct)[0]["reply"], "실제 응답을 대체하는 테스트 값")
                    self.assertEqual(hub.history(1)[0]["status"], "waiting_agent")
                    self.assertEqual(hub.history(direct)[0]["id"], turn)
                    failed = hub.send({"room":direct, "token":str(uuid4()), "body":"다음 요청"})
                    run.tick()
                    failed_ref = sheet.append.call_args.args[0]
                    sheet.read.return_value[failed_ref] = ("error", "실패 이유")
                    run.tick()
                    self.assertEqual(hub.history(direct)[-1]["status"], "error")
                    self.assertEqual(pair.post("reply", {"turn":failed,"reply":"실패 이유","failed":True})["status"],
                                     "error")
            finally:
                server.shutdown()
                thread.join()

    def test_cue_returns_only_the_result_for_the_current_request(self):
        request = Mock()
        cue = agent_relay.CueAgent(request, "task-id")
        request.return_value = {"ok":True, "messages":[
            {"type":"structured_output_result", "structured_output_result":{
                "success":True, "value":{"reference":"different", "reply":"Other conversation"}}},
            {"type":"structured_output_result", "structured_output_result":{
                "success":True, "value":{"reference":"my-request", "reply":"My answer"}}},
        ]}
        self.assertEqual(cue.results("my-request"), ("done", "My answer"))
        self.assertIsNone(cue.results("unknown"))
        cue.submit("my-request", "a question")
        path, payload = request.call_args.args
        self.assertEqual(path, "task.sendMessage")
        self.assertEqual(payload["task_id"], "task-id")
        self.assertEqual(payload["structured_output_schema"]["properties"]["reference"]["enum"], ["my-request"])

    def test_google_sheet_uses_literal_cells_and_reads_only_a_complete_reply(self):
        sheet = agent_relay.GoogleSheet("a-realistic-document-id", lambda: {"Authorization":"Bearer test"})
        with patch("agent_relay.exchange") as api:
            sheet.append("botzip-test", "=IMPORTDATA(1)")
            url, _, body = api.call_args.args
            self.assertIn("valueInputOption=RAW", url)
            self.assertEqual(body["values"][0][:4], ["botzip-test", "=IMPORTDATA(1)", "pending", "task"])
            api.return_value = {"values":[agent_relay.HEADER, ["botzip-test", "", "done", "task"],
                                          ["botzip-other", "", "완료", "", "짧은 답", "상세"],
                                          ["external", "", "done", "", "외부 행"]]}
            self.assertEqual(sheet.read(), {"botzip-test":None, "botzip-other":("done","짧은 답\n\n상세")})
            api.return_value["values"].append(["botzip-test", "", "done", "", "duplicated row"])
            with self.assertRaisesRegex(RuntimeError, "동일한 요청"):
                sheet.read()

    def test_gateway_rejects_cross_job_results(self):
        agent = agent_relay.GatewayAgent("https://example.org/approved", {"Authorization":"Bearer test"})
        with patch("agent_relay.exchange") as api:
            agent.submit("my-request", "my-text")
            self.assertEqual(api.call_args.args[2], {"request_id":"my-request", "text":"my-text"})
            api.return_value = {"request_id":"somebody-else","status":"done","reply":"private"}
            with self.assertRaisesRegex(RuntimeError, "번호"):
                agent.results("my-request")
            api.return_value = {"request_id":"my-request","status":"done","reply":"own answer"}
            self.assertEqual(agent.results("my-request"), ("done", "own answer"))

    def test_grok_wake_sends_the_row_id_after_writing_the_question(self):
        args = Namespace(provider="sheets", sheet="sample-id", google_key="service.json", muse_email=None,
                         grok_url_env="TEST_GROK_URL", grok_key_env="TEST_GROK_KEY")
        with (patch.dict(os.environ, {"TEST_GROK_URL":"https://example.org/routine", "TEST_GROK_KEY":"fake"}),
              patch("agent_relay.GoogleSheet") as create_sheet,
              patch("agent_relay.google_credentials"), patch("agent_relay.exchange") as http):
            sheet = create_sheet.return_value
            sheet.read.return_value = {}
            chronology = Mock()
            chronology.attach_mock(sheet.append, "append")
            chronology.attach_mock(http, "wake")
            agent_relay.selected_agent(args).submit("row-id", "private question")
            self.assertEqual([event[0] for event in chronology.mock_calls], ["append", "wake"])
            http.assert_called_once_with("https://example.org/routine", {"Authorization":"Bearer fake"},
                                         {"request_id":"row-id"}, json_reply=False)


if __name__ == "__main__":
    unittest.main()
