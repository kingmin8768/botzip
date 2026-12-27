"""Move pending messages between a selected Botzip room and an authorized agent."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
from email.message import EmailMessage
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import smtplib
import sqlite3
import ssl
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from bridge_stdio import Session


HEADER = ["Id", "Task", "Status", "Category", "Reply", "Result", "CreatedAt", "UpdatedAt"]
MAX_BYTES = 8 * 1024 * 1024
BOT_ERROR = "외부 봇이 작업을 끝내지 못했습니다."


class Rejected(RuntimeError):
    """The receiving service explicitly rejected the write."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


def exchange(url, headers, payload=None, *, json_reply=True):
    request = Request(url, None if payload is None else json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type":"application/json", **headers})
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            if not json_reply:
                return None
            raw = response.read(MAX_BYTES + 1)
        value = json.loads(raw) if len(raw) <= MAX_BYTES else None
        if not isinstance(value, dict):
            raise ValueError
        return value
    except HTTPError as error:
        status = error.code
        error.close()
        kind = Rejected if 400 <= status < 500 and status != 408 else RuntimeError
        raise kind(f"외부 서비스가 HTTP {status}를 반환했습니다.") from None
    except (OSError, ValueError, RecursionError, URLError):
        raise RuntimeError("외부 서비스 응답을 확인할 수 없습니다.") from None


class GoogleSheet:
    def __init__(self, sheet_id, authorization):
        if not re.fullmatch(r"[\w-]{15,150}", sheet_id, re.ASCII):
            raise ValueError("구글 시트 주소에서 문서 ID를 확인하세요.")
        self.url = f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/" + quote("Tasks!A:H")
        self.authorization = authorization

    def read(self):
        rows = exchange(self.url + "?valueRenderOption=UNFORMATTED_VALUE", self.authorization()).get("values", [])
        if not rows or rows[0] != HEADER:
            raise RuntimeError("전용 시트의 Tasks 탭과 A:H 제목을 확인하세요.")
        results = {}
        for row in rows[1:]:
            if not row or not isinstance(row[0], str) or not row[0].startswith("botzip-"):
                continue
            reference = row[0]
            if reference in results:
                raise RuntimeError("시트에서 동일한 요청 ID가 두 번 발견되었습니다.")
            _, _, status, _, reply, result, _, _ = (row + [""] * 8)[:8]
            status = {"완료":"done", "실패":"failed"}.get(status, status)
            reply = "\n\n".join(dict.fromkeys(v.strip() for v in (reply, result) if isinstance(v, str) and v.strip()))
            if status == "failed":
                results[reference] = ("error", reply or BOT_ERROR)
            elif status == "done" and reply:
                results[reference] = ("done", reply)
            else:
                results[reference] = None
        return results

    def append(self, reference, message):
        created = datetime.now(timezone.utc).isoformat(timespec="seconds")
        exchange(self.url + ":append?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
                 self.authorization(), {"values":[[reference, message, "pending", "task", "", "", created, ""]]})


def google_credentials(path):
    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2.service_account import Credentials
    except ImportError:
        raise ValueError('구글 시트 연결에는 python -m pip install "google-auth[requests]"가 필요합니다.') from None
    info = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(info, dict) or info.get("token_uri") != "https://oauth2.googleapis.com/token":
        raise ValueError("Google이 발급한 서비스 계정 키 파일을 선택하세요.")
    credentials = Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets"])

    def headers():
        try:
            result = {}
            credentials.before_request(partial(GoogleRequest(), timeout=15), "GET",
                                       "https://sheets.googleapis.com/", result)
            return result
        except Exception:
            raise RuntimeError("시트 전용 Google 계정의 인증이나 키를 확인하세요.") from None

    return headers


class SheetAgent:
    def __init__(self, sheet, wake=None):
        self.sheet = sheet
        self.wake = wake

    def results(self, reference):
        return self.sheet.read().get(reference)

    def submit(self, reference, message):
        if reference not in self.sheet.read():
            self.sheet.append(reference, message)
        if self.wake:
            self.wake(reference)


class CueAgent:
    def __init__(self, request, task):
        self.request = request
        self.task = task

    def submit(self, reference, message):
        self.request("task.sendMessage", {
            "task_id":self.task,
            "message":{"content":f"[Botzip {reference}]\n{message}"},
            "structured_output_schema":{
                "type":"object", "additionalProperties":False, "required":["reference", "reply"],
                "properties":{
                    "reference":{"type":"string", "enum":[reference]},
                    "reply":{"type":"string", "description":"이번 요청에 대한 최종 답변"},
                },
            },
        })

    def results(self, reference):
        query = urlencode({"task_id":self.task, "order":"desc", "limit":80})
        messages = self.request("task.listMessages?" + query).get("messages")
        if not isinstance(messages, list):
            raise RuntimeError("Manus에서 메시지 목록을 확인할 수 없습니다.")
        failed = False
        for event in messages:
            kind = event.get("type")
            if kind == "user_message":
                content = (event.get("user_message") or {}).get("content", "")
                if failed and content.startswith(f"[Botzip {reference}]\n"):
                    return "error", "Cue 작업이 실패했습니다. Cue에서 작업 상태를 확인하세요."
                break
            if kind == "status_update":
                failed |= (event.get("status_update") or {}).get("agent_status") == "error"
            if kind != "structured_output_result":
                continue
            output = event.get("structured_output_result") or {}
            value = output.get("value") or {}
            failed |= output.get("success") is False
            if value.get("reference") == reference and output.get("success") is True:
                return "done", value.get("reply")
        return None


class GatewayAgent:
    """Link a user-authorized adapter that can accept jobs and return results later."""

    def __init__(self, base, headers):
        target = urlsplit(base)
        if (not target.hostname or target.username or target.password or target.query or target.fragment or
                (target.scheme != "https" and (target.scheme != "http" or
                 target.hostname not in ("localhost", "127.0.0.1", "::1")))):
            raise ValueError("게이트웨이의 HTTPS 또는 로컬 주소를 확인하세요.")
        self.url = base.rstrip("/") + "/jobs"
        self.headers = headers

    def submit(self, reference, message):
        exchange(self.url, self.headers, {"request_id":reference, "text":message}, json_reply=False)

    def results(self, reference):
        try:
            result = exchange(self.url + "/" + quote(reference), self.headers)
        except Rejected as error:
            raise RuntimeError(f"게이트웨이의 답변을 가져오지 못했습니다. {error}") from None
        if result.get("request_id") != reference:
            raise RuntimeError("게이트웨이의 답변 번호가 요청과 다릅니다.")
        if result.get("status") in ("done", "error"):
            return result["status"], result.get("reply")
        return None


def locks(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS submitted (reference TEXT PRIMARY KEY)")
    return db


class Worker:
    def __init__(self, session, state, room, agent):
        self.session = session
        self.state = state
        self.room = room
        self.agent = agent

    def tick(self):
        # ponytail: one active request per room, so a shared remote thread
        # cannot have two structured-output requests armed at once.
        items = self.session.post("inbox", {"room":self.room, "limit":1})["items"]
        for item in items:
            turn = item["turn"]
            reference = "botzip-" + hashlib.sha256(f"{self.session.token}:{turn}".encode()).hexdigest()[:28]
            if self.state.execute("SELECT 1 FROM submitted WHERE reference=?", (reference,)).fetchone():
                result = self.agent.results(reference)
                if result:
                    status, reply = result
                    if isinstance(reply, str) and reply.strip():
                        self.reply(turn, status, reply)
                continue
            with self.state:
                claimed = self.state.execute("INSERT OR IGNORE INTO submitted VALUES (?)", (reference,)).rowcount
            if claimed:
                try:
                    self.agent.submit(reference, item["text"])
                except Rejected as error:
                    self.reply(turn, "error", str(error))

    def reply(self, turn, status, reply):
        self.session.post("reply", {"turn":turn, "reply":reply.strip()[:4000], "failed":status == "error"})


def checked_setting(name):
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name):
        raise ValueError("환경 변수의 이름을 입력하세요.")
    value = os.environ.get(name)
    if not value or not value.isascii() or re.search(r"[\x00-\x20\x7f]", value):
        raise ValueError(f"{name} 환경 변수 값을 확인하세요.")
    return value


def muse_mail(args):
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@muse\.ai", args.muse_email):
        raise ValueError("Muse 설정에 표시된 @muse.ai 주소를 사용하세요.")
    if (not args.smtp_host or not 1 <= args.smtp_port <= 65535 or not args.mail_from
            or not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+", args.mail_from)):
        raise ValueError("Muse에서 확인한 발신 주소와 SMTP 서버를 지정하세요.")
    key = checked_setting(args.smtp_key_env)

    def wake(reference):
        mail = EmailMessage()
        mail["From"], mail["To"] = args.mail_from, args.muse_email
        mail["Subject"] = f"Botzip {reference}"
        mail.set_content(f"설정한 비공개 Botzip 작업함에서 {reference} 행 하나를 확인하고 답을 기록해 주세요.")
        try:
            with smtplib.SMTP_SSL(args.smtp_host, args.smtp_port, timeout=15,
                                  context=ssl.create_default_context()) as smtp:
                smtp.login(args.mail_from, key)
                smtp.send_message(mail)
        except (OSError, smtplib.SMTPException):
            raise RuntimeError("시트에는 저장했지만 Muse로 시작 메일을 보냈는지 확인할 수 없습니다.") from None

    return wake


def selected_agent(args):
    if args.provider == "gateway":
        return GatewayAgent(args.url, {"Authorization":"Bearer " + checked_setting(args.key_env)})
    if args.provider == "cue":
        key = checked_setting(args.key_env)

        def manus(path, payload=None):
            data = exchange("https://api.manus.ai/v2/" + path, {"x-manus-api-key":key}, payload)
            if data.get("ok") is not True:
                raise RuntimeError("Manus가 요청 결과를 확인해 주지 않았습니다.")
            return data

        return CueAgent(manus, args.task)
    wake = muse_mail(args) if args.muse_email else None
    if args.grok_url_env:
        url = checked_setting(args.grok_url_env)
        host = urlsplit(url)
        if host.scheme != "https" or not host.hostname or host.username or host.password or host.fragment:
            raise ValueError("Grok Bot 루틴 화면에서 받은 공식 HTTPS 웹훅 URL을 사용하세요.")
        key = checked_setting(args.grok_key_env)

        def wake(reference):
            try:
                exchange(url, {"Authorization":"Bearer " + key}, {"request_id":reference}, json_reply=False)
            except Rejected as error:
                # The row already exists. Leave it available for a scheduled run.
                raise RuntimeError(f"시트에 저장했지만 루틴 시작 요청이 실패했습니다. {error}") from None

    sheet = GoogleSheet(args.sheet, google_credentials(args.google_key))
    sheet.read()
    return SheetAgent(sheet, wake)


def main():
    parser = argparse.ArgumentParser(description="봇집 외부 에이전트 연결 워커")
    parser.add_argument("--pair", type=Path, required=True, help="봇집에서 발급한 비공개 설정 JSON")
    parser.add_argument("--room", type=int, help="이 워커에 연결할 개인톡 room 번호")
    parser.add_argument("--state", type=Path, help="중복 전송을 방지하는 로컬 DB 경로")
    parser.add_argument("--interval", type=int, default=10, help="봇집·결과 확인 간격(초)")
    command = parser.add_mutually_exclusive_group()
    command.add_argument("--pair-only", action="store_true")
    command.add_argument("--close-turn", type=int, help="지정한 대기 요청을 실패로 마무리")
    modes = parser.add_subparsers(dest="provider")
    sheets = modes.add_parser("sheets")
    sheets.add_argument("--sheet", required=True)
    sheets.add_argument("--google-key", required=True)
    wake = sheets.add_mutually_exclusive_group()
    wake.add_argument("--grok-url-env")
    wake.add_argument("--muse-email")
    sheets.add_argument("--grok-key-env", default="BOTZIP_GROK_WEBHOOK_KEY")
    sheets.add_argument("--smtp-host")
    sheets.add_argument("--smtp-port", type=int, default=465)
    sheets.add_argument("--mail-from")
    sheets.add_argument("--smtp-key-env", default="BOTZIP_MUSE_SMTP_PASSWORD")
    cue = modes.add_parser("cue")
    cue.add_argument("--task", required=True)
    cue.add_argument("--key-env", default="BOTZIP_MANUS_API_KEY")
    gateway = modes.add_parser("gateway")
    gateway.add_argument("--url", required=True)
    gateway.add_argument("--key-env", default="BOTZIP_GATEWAY_KEY")
    args = parser.parse_args()
    if not args.pair_only and (not args.room or not 0 < args.room < 2**63 or
                               (args.close_turn is None and (not args.provider or args.interval < 10))):
        parser.error("제공자, 개인톡 번호, 10초 이상의 확인 간격을 지정하세요.")
    try:
        config = json.loads(args.pair.read_text(encoding="utf-8-sig"))["mcpServers"]
        if len(config) != 1:
            raise ValueError
        env = next(iter(config.values()))["env"]
        port, token = int(env["BOTZIP_BRIDGE_PORT"]), env["BOTZIP_BRIDGE_TOKEN"]
        if not 1 <= port <= 65535 or not re.fullmatch(r"[0-9a-f]{64}", token):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.error("봇집에서 발급한 비공개 설정 JSON을 확인하세요.")
    session = Session(port, token)
    try:
        session.post("hello", {})
        if args.pair_only:
            print("봇집 연결을 확인했습니다.")
            return
        if args.close_turn is not None:
            pending = session.post("inbox", {"room":args.room, "limit":1})["items"]
            if not pending or pending[0]["turn"] != args.close_turn:
                parser.error("이 개인톡에서 가장 먼저 대기 중인 요청 번호를 입력하세요.")
            session.post("reply", {"turn":args.close_turn, "reply":"외부 작업의 응답 확인을 중단했습니다.", "failed":True})
            return
        agent = selected_agent(args)
        state = args.state or args.pair.with_suffix(".sqlite3")
        with closing(locks(state)) as db:
            worker = Worker(session, db, args.room, agent)
            print(f"봇집 대화방 {args.room} 대기 중", flush=True)
            while True:
                try:
                    worker.tick()
                except (RuntimeError, OSError, sqlite3.Error) as error:
                    message = str(error) if isinstance(error, RuntimeError) else "로컬 상태 DB를 확인하세요."
                    print(message, file=sys.stderr, flush=True)
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return
    except ValueError as error:
        parser.error(str(error))
    except (RuntimeError, OSError, sqlite3.Error):
        parser.error("봇집 로컬 연결과 작업 상태 DB를 확인하세요.")


if __name__ == "__main__":
    main()
