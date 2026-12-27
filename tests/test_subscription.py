import json
from pathlib import Path
import sys
import tempfile
import unittest

import subscription


class LocalRunnerTest(unittest.TestCase):
    def test_custom_acp_uses_completed_session_and_denies_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runner = root / "runner.py"
            runner.write_text("""
import json, sys
def receive():
    return json.loads(sys.stdin.readline())
def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)
def respond(method, result):
    request = receive()
    assert request["method"] == method
    send({"id": request["id"], "result": result})
respond("initialize", {"protocolVersion": 1})
respond("session/new", {"sessionId": "mine"})
prompt = receive()
assert prompt["method"] == "session/prompt"
send({"id": 200, "method": "session/request_permission", "params": {}})
assert receive()["result"]["outcome"]["outcome"] == "cancelled"
for session, text in [("other", "foreign"), ("mine", "answer")]:
    send({"method": "session/update", "params": {"sessionId": session, "update": {
        "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}}})
send({"id": prompt["id"], "result": {"stopReason": "end_turn"}})
""", encoding="utf-8")
            spec = {"id": "local-review", "label": "Reviewer", "executable": sys.executable,
                    "args": [str(runner)]}
            (root / subscription.CONFIG).write_text(json.dumps({"runners": [spec]}), encoding="utf-8")
            self.assertEqual(subscription.call("local-review", "Review", root, root), "answer")
            with self.assertRaises(ValueError):
                subscription.call(str(runner), "Review", root, root)
