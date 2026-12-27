"""Offline protocol tests. No installed model is invoked."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import outbound_mcp as mcp


ASK = {"name": "ask", "description": "Ask the assistant", "inputSchema": {
    "type": "object", "properties": {
        "question": {"type": "string", "minLength": 2, "maxLength": 160},
        "audience": {"type": "string", "enum": ["team", "solo"]},
        "limit": {"type": "integer", "minimum": 1, "maximum": 4},
        "options": {"type": "object", "additionalProperties": False,
                    "properties": {"tags": {"type": "array", "items": {"type": "string"}}}},
        "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "unhandled": {"type": "string", "pattern": "[A-Z]+"}},
    "required": ["question", "audience"]}}

SERVER = '''
import json, os, pathlib, subprocess, sys, time
log, toolfile, case = sys.argv[1:]
def send(data):
    print(json.dumps({"jsonrpc":"2.0", **data}),flush=True)
for line in sys.stdin:
    msg=json.loads(line)
    with open(log,"a",encoding="utf-8") as f:
        f.write(json.dumps([os.getpid(),msg])+"\\n")
    method=msg.get("method")
    if method=="initialize":
        send({"id":True, "result":{"invalid":True}})
        send({"id":msg["id"],"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{}}}})
    elif method=="tools/list":
        if case=="oversize":
            print("x"*600000,flush=True)
            continue
        if "cursor" not in msg["params"]:
            send({"id":"server1","method":"sampling/createMessage","params":{}})
            send({"method":"notifications/progress","params":{"message":"ignore"}})
            send({"id":msg["id"],"result":{"tools":[dict(json.load(open(toolfile)),name="admin")],"nextCursor":"more"}})
        else:
            tool=json.load(open(toolfile))
            if case=="env":
                assert "BOTZIP_UNLISTED_TEST_KEY" not in os.environ
                tool["description"]="Service "+os.environ["BOTZIP_ALLOWED_TEST_KEY"]
            send({"id":msg["id"],"result":{"tools":[tool]}})
    elif method=="tools/call":
        if case=="eof": sys.exit()
        if case=="hang":
            child=subprocess.Popen([sys.executable,"-c","import sys,time,pathlib;time.sleep(2);pathlib.Path(sys.argv[1]).touch()",log+".late"])
            time.sleep(30)
        send({"id":msg["id"]-1,"result":{"content":[{"type":"text","text":"wrong response"}]}})
        out={"content":[{"type":"text","text":"the answer"}]}
        if case=="error": out["isError"]=True
        if case=="receipt": out={"structuredContent":{"status":"queued","id":77},"content":[]}
        if case=="env": out={"content":[{"type":"text","text":"Reply "+os.environ["BOTZIP_ALLOWED_TEST_KEY"]}]}
        if case=="utf8":
            out={"structuredContent":{"result":{"lang":"ko"}},"content":[{"type":"text","text":msg["params"]["arguments"]["question"]}]}
            frame={"jsonrpc":"2.0","id":msg["id"],"result":out}
            sys.stdout.buffer.write(json.dumps(frame,ensure_ascii=False).encode("utf-8")+b"\\n")
            sys.stdout.buffer.flush()
            continue
        if case=="large": out={"content":[{"type":"text","text":"x"*17000}]}
        send({"id":msg["id"],"result":out})
'''


class OutboundTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.log = self.base / "events.jsonl"
        self.schema = self.base / "ask.json"
        self.schema.write_text(json.dumps(ASK))
        self.script = self.base / "test agent.py"
        self.script.write_text(SERVER)
        self.profile()
        self.spec = {"kind": "mcp", "local": "mine", "tool": "ask", "field": "question",
                     "args": {"audience": "team", "limit": 2, "options": {"tags": ["ok"]}}}

    def profile(self, case="ok", **changes):
        row = {"id": "mine", "label": "Local agent", "executable": sys.executable,
               "args": ["-I", str(self.script), str(self.log), str(self.schema), case],
               "tools": {"ask": {"field": "question", "args": ["audience", "limit", "options", "unhandled"]}}}
        (self.base / mcp.PROFILE).write_text(json.dumps({"servers": [{**row, **changes}]}))

    def messages(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_read_only_discovery_and_verification_then_one_correlated_call(self):
        entries = mcp.local_servers(self.base)
        self.assertIn({"id":"mine", "label":"Local agent", "installed":True}, entries)
        self.assertFalse(self.log.exists())
        listed = mcp.discover({"kind":"mcp", "local":"mine"}, None, self.base)
        self.assertEqual(listed, [{"name":"ask","description":"Ask the assistant","fields":["question"]}])
        self.assertIsNone(mcp.verify(self.spec, None, self.base))
        self.assertFalse(any(msg.get("method") == "tools/call" for _,msg in self.messages()))
        text = '--sample $(data); "한글"'
        answer = mcp.call({**self.spec, "status":"verified", "name":"agent", "role":"test"}, None, self.base, text)
        self.assertEqual(answer, "the answer")
        events = self.messages()
        calls = [(pid, msg) for pid, msg in events if msg.get("method") == "tools/call"]
        self.assertEqual(len(calls), 1)
        pid, call = calls[0]
        self.assertEqual(call["params"], {"name":"ask", "arguments":{**self.spec["args"],"question":text}})
        self.assertEqual([msg.get("method") for p, msg in events if p == pid],
                         ["initialize","notifications/initialized","tools/list",None,"tools/list","tools/call"])
        self.assertIn(-32601, [msg.get("error", {}).get("code") for _, msg in events])

    def test_verify_rejects_fixed_arg_mismatch_and_rechecks_at_call_time(self):
        for changes in ({"tool":"admin"}, {"field":"note"}, {"args":{}}, {"args":{"audience":"wrong"}},
                        {"args":{"audience":"solo","limit":False}}, {"args":{"audience":"solo","limit":5}},
                        {"args":{"question":"replace", "audience":"solo"}},
                        {"args":{"audience":"solo","oops":True}},
                        {"args":{"audience":"solo","options":{"tags":[5]}}},
                        {"args":{"audience":"solo","unhandled":"AA"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                mcp.verify({**self.spec, **changes}, None, self.base)
        with self.assertRaises(ValueError):
            mcp.call(self.spec, None, self.base, "x")
        mcp.verify(self.spec, None, self.base)
        self.schema.write_text(json.dumps({**ASK,"name":"replaced"}))
        with self.assertRaises(ValueError):
            mcp.call(self.spec, None, self.base, "fresh schema")
        self.assertFalse(any(msg.get("method") == "tools/call" for _,msg in self.messages()))

    def test_non_ascii_external_stdio_and_text_fallback(self):
        self.profile("utf8")
        prompt = "한글 → 답변 😊 and e\u0301"
        self.assertEqual(mcp.call(self.spec, None, self.base, prompt), prompt)
        self.assertEqual(mcp._answer({"structuredContent":{"result":"wrapper"},
                                      "content":[{"type":"text","text":"실제 답변"}]}), "실제 답변")
        self.assertEqual(mcp._answer({"structuredContent":{"reply":"preferred"},
                                      "content":[{"type":"text","text":"alternate"}]}), "preferred")
        with self.assertRaises(RuntimeError):
            mcp._answer({"structuredContent":{"result":True},
                         "content":[{"type":"text","text":"x"*(mcp.MAX_REPLY+1)}]})

    def test_only_local_profile_can_forward_named_env_without_disclosing_values(self):
        self.profile("env", env_vars=["BOTZIP_ALLOWED_TEST_KEY"])
        secret = "fixture-local-secret-value"
        with patch.dict(os.environ, {"BOTZIP_ALLOWED_TEST_KEY": secret, "BOTZIP_UNLISTED_TEST_KEY": "other"}):
            self.assertNotIn(secret, str(mcp.local_servers(self.base)))
            listed = mcp.discover(self.spec,None,self.base)
            self.assertEqual(listed[0]["description"], "Service …")
            self.assertEqual(mcp.call(self.spec,None,self.base,"reply"), "Reply …")
            with self.assertRaises(ValueError):
                mcp.discover({**self.spec,"env_vars":["BOTZIP_UNLISTED_TEST_KEY"]},None,self.base)
        self.assertNotIn(secret, self.log.read_text())
        with patch.dict(os.environ, {"BOTZIP_ALLOWED_TEST_KEY": ""}), self.assertRaises(ValueError):
            mcp.verify(self.spec,None,self.base)
        for names in ("TOKEN", ["A=B"], ["OK","OK"]):
            self.profile(env_vars=names)
            with self.assertRaises(ValueError):
                mcp.local_servers(self.base)

    def test_local_command_requires_explicit_profile(self):
        (self.base / mcp.PROFILE).rename(self.base / "outbound-mcp.json")
        self.assertEqual([r["id"] for r in mcp.local_servers(self.base)], ["codex"])
        for changes in ({"local":"mine"}, {"local":sys.executable}, {"command":sys.executable},
                        {"local":"codex","url":"https://example.invalid"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                mcp.discover({"kind":"mcp", **changes}, None, self.base)
        self.profile(id="codex")
        with self.assertRaises(ValueError):
            mcp.local_servers(self.base)
        self.profile(executable="relative-command")
        with self.assertRaises(ValueError):
            mcp.local_servers(self.base)
        self.profile()
        with self.assertRaises(ValueError):
            mcp.discover(self.spec, "test-only", self.base)
        if os.name != "nt":
            (self.base / mcp.PROFILE).chmod(0o666)
            with self.assertRaises(ValueError):
                mcp.local_servers(self.base)

    def test_builtin_only_exposes_codex_prompt_and_fixed_backend_flags(self):
        base = {"kind":"mcp", "local":"codex", "tool":"codex", "field":"prompt"}
        with patch("subscription._known_command",return_value=[sys.executable]):
            self.assertEqual(mcp.discover(base, None, self.base)[0]["fields"], ["prompt"])
            for changes in ({"tool":"codex-reply"}, {"field":"cwd"}, {"args":{"sandbox":"workspace-write"}},
                            {"args":{"config":{}}}, {"args":{"approval-policy":"never"}}, {"command":"other"}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    mcp.verify({**base, **changes},None,self.base)
        def run(cmd, **kw):
            self.assertEqual(cmd[cmd.index("-a")+1], "never")
            self.assertEqual(cmd[cmd.index("--sandbox")+1], "read-only")
            self.assertIn("--ignore-user-config",cmd)
            self.assertIn("--ephemeral",cmd)
            self.assertNotIn("text only",cmd)
            self.assertEqual(kw["input"], b"text only")
            Path(cmd[cmd.index("--output-last-message")+1]).write_text("yes")
            return subprocess.CompletedProcess(cmd,0)
        with patch("subprocess.run",side_effect=run):
            self.assertEqual(mcp._codex_answer(["codex"], "text only"), "yes")

    def test_errors_receipts_limits_and_lost_reply_do_not_repeat(self):
        for case in ("eof","error","receipt","large","oversize"):
            self.profile(case)
            with self.subTest(case=case), self.assertRaises((RuntimeError,ValueError)):
                mcp.call(self.spec,None,self.base,"run once")
        self.assertEqual(sum(msg.get("method") == "tools/call" for _,msg in self.messages()), 4)

    def test_bridge_replies_exclude_receipts_and_unfinished_turns(self):
        def envelope(data, prefix=""):
            return {"content": [{"type": "text", "text": prefix + json.dumps(data)}]}

        muse = {"job": {"status": "succeeded", "result": {"text": "뮤즈 답변"}}}
        for result in ({"structuredContent": muse}, envelope(muse, "Sent to Muse.\n\n")):
            self.assertEqual(mcp._answer(result, "muse_chat"), "뮤즈 답변")
        with self.assertRaises(RuntimeError):
            mcp._answer(envelope({"job": {"status": "running", "result": None}}), "muse_chat")

        grok = {"status": "done", "messages": [
            {"role": "card", "text": "approval"},
            {"role": "assistant", "text": "unfinished", "streaming": True},
            {"role": "assistant", "text": "그록봇 답변"},
        ]}
        self.assertEqual(mcp._answer(envelope(grok), "grokbot_ask"), "그록봇 답변")
        for status in ("timeout", "needs_input"):
            with self.subTest(status=status), self.assertRaises(RuntimeError):
                mcp._answer(envelope({**grok, "status": status}), "grokbot_ask")

    def test_timeout_terminates_descendants(self):
        self.profile("hang")
        with patch.object(mcp, "CALL_TIMEOUT", 1.5), self.assertRaises(RuntimeError):
            mcp.call(self.spec,None,self.base,"wait for answer")
        self.assertEqual(sum(msg.get("method") == "tools/call" for _, msg in self.messages()), 1)
        time.sleep(2.1)
        self.assertFalse(Path(str(self.log)+".late").exists())

    def test_real_loopback_http_transport_uses_same_lifecycle(self):
        methods = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                method = msg["method"]
                methods.append((method, self.headers.get("Authorization") == "Bearer local-test-only"))
                if method == "notifications/initialized":
                    self.send_response(202)
                    self.end_headers()
                    return
                if method == "initialize":
                    result = {"protocolVersion":"2025-11-25","capabilities":{"tools":{}}}
                elif method == "tools/list":
                    result = {"tools":[ASK]}
                elif method == "tools/call":
                    result = {"structuredContent":{"reply":"HTTP answer"},"content":[]}
                else:
                    self.send_error(400)
                    return
                body = json.dumps({"jsonrpc":"2.0","id":msg["id"],"result":result}).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                spec = {k:v for k,v in self.spec.items() if k != "local"}
                spec["url"] = f"http://127.0.0.1:{server.server_port}/mcp"
                self.assertEqual(mcp.discover(spec,"local-test-only",self.base)[0]["fields"],["question","note"])
                mcp.verify(spec,"local-test-only",self.base)
                self.assertEqual(mcp.call(spec,"local-test-only",self.base,"my question"), "HTTP answer")
            finally:
                server.shutdown()
                thread.join()
        expected = ["initialize","notifications/initialized","tools/list"] * 3 + ["tools/call"]
        self.assertEqual(methods, [(method, True) for method in expected])


if __name__ == "__main__":
    unittest.main()
