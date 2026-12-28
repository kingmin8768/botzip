"""User-owned transports, credentials and the bot identities which share them."""

from contextlib import closing, ExitStack
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

import bridge
import credential_vault
import device_setup
import devices
import knowledge
import outbound_mcp
import subscription
import team
import workspace


WINDOWS_STORAGE = os.name == "nt"
LOCAL_MODELS = {"Ollama": "http://127.0.0.1:11434/v1", "LM Studio": "http://127.0.0.1:1234/v1",
                "llama.cpp": "http://127.0.0.1:8080/v1"}


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS connections(
        id TEXT PRIMARY KEY, label TEXT NOT NULL UNIQUE COLLATE NOCASE, spec TEXT NOT NULL,
        status TEXT NOT NULL, detail TEXT NOT NULL, secret BLOB, needs_secret INTEGER NOT NULL,
        version INTEGER NOT NULL DEFAULT 1)""")
    db.execute("""CREATE TABLE IF NOT EXISTS connection_bots(
        name TEXT PRIMARY KEY COLLATE NOCASE, role TEXT NOT NULL,
        connection_id TEXT NOT NULL REFERENCES connections(id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS room_coordinators(
        room INTEGER PRIMARY KEY REFERENCES rooms(id), connection_id TEXT NOT NULL REFERENCES connections(id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS automatic_routes(
        source TEXT PRIMARY KEY REFERENCES connections(id), target TEXT NOT NULL REFERENCES connections(id),
        CHECK (source != target))""")
    db.execute("CREATE TABLE IF NOT EXISTS retired_credentials(ref BLOB PRIMARY KEY)")
    bridge.install(db)


def _dpapi(data, protect):
    """Windows user-scoped protection. Never store plaintext credentials in chat data."""
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.cast(source, ctypes.c_void_p))
    outgoing = Blob()
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = dll.CryptProtectData if protect else dll.CryptUnprotectData
    if not operation(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise ValueError("Windows 자격 증명을 열 수 없습니다. 현재 사용자로 연결 키를 다시 입력하세요.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(outgoing.data))


def _resource(db, conn_id):
    if not isinstance(conn_id, str):
        raise ValueError("연결을 선택하세요.")
    row = db.execute("SELECT * FROM connections WHERE id=?", (conn_id,)).fetchone()
    if not row:
        raise ValueError("연결을 찾을 수 없습니다.")
    return row


def _mcp_endpoint(raw, data_dir):
    if ("local" in raw) == ("url" in raw):
        raise ValueError("로컬 봇 실행기 또는 MCP 서버 주소 하나를 선택하세요.")
    if "url" in raw:
        team._endpoint(raw["url"])
        return {"kind": "mcp", "url": raw["url"]}
    server = workspace.label(raw["local"], 100)
    if not any(item["id"] == server and item["installed"] for item in outbound_mcp.local_servers(data_dir)):
        raise ValueError("이 PC에서 사용할 수 있는 봇 실행기를 선택하세요.")
    return {"kind": "mcp", "local": server}


def _bearer(value, spec):
    if value is None or value == "":
        return None
    if (spec["kind"] not in ("openai", "http", "mcp") or "url" not in spec
            or not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,8192}", value)):
        raise ValueError("인증 키 형식을 확인하세요.")
    return value


def _validated(raw, data_dir):
    if not isinstance(raw, dict):
        raise ValueError("연결 유형을 선택하세요.")
    kind = raw.get("kind")
    fields = {"subscription": {"runner"}, "openai": {"url", "model", "timeout_seconds", "structured_plans"}, "http": {"url"},
              "device": {"host", "project", "platform", "action"},
              "manual": {"service", "url"}, "paired": {"service"},
              "mcp": {"local", "url", "tool", "field", "args"}}
    if not isinstance(kind, str) or kind not in fields or raw.keys() - fields[kind] - {"kind"}:
        raise ValueError("지원하는 연결 유형과 입력값을 확인하세요.")
    spec = {"kind": kind}
    if kind == "mcp":
        spec = _mcp_endpoint(raw, data_dir)
        spec.update({key: workspace.label(raw.get(key), 256) for key in ("tool", "field")})
        if "args" in raw:
            args = raw["args"]
            if (not isinstance(args, dict) or spec["field"] in args or
                    len(json.dumps(args, allow_nan=False).encode()) > 8192):
                raise ValueError("고정 인수는 요청 필드를 제외한 8 KiB 이하의 JSON 객체여야 합니다.")
            spec["args"] = args
    elif kind in ("openai", "http", "device"):
        for key, value in raw.items():
            if key != "kind":
                spec[key] = value if key in ("timeout_seconds", "structured_plans") else workspace.label(value, 2048)
        team._validate({**spec, "name": "연결", "role": "연결 확인"})
    elif kind == "subscription":
        runner = workspace.label(raw.get("runner"), 100)
        if runner not in {r["id"] for r in subscription.runners(data_dir)}:
            raise ValueError("이 호스트에 등록된 실행기를 선택하세요.")
        spec["runner"] = runner
    else:
        spec["service"] = workspace.label(raw.get("service", ""), 80, required=False)
        if kind == "manual" and raw.get("url"):
            url = workspace.label(raw["url"], 2048)
            parts = urlsplit(url)
            if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                    or "\\" in url or any(ord(c) < 33 for c in url)):
                raise ValueError("기존 대화의 HTTPS 주소를 입력하세요.")
            spec["url"] = url
    return spec


class Connections:
    def __init__(self, connect, data_dir):
        self.db = connect
        self.data_dir = Path(data_dir)
        self.session_keys = {}
        self.unreadable = set()
        self.revision = 0  # In-memory changes are invisible to SQLite's data_version.

    def key(self, row):
        if not row["needs_secret"]:
            return None
        if row["secret"]:
            try:
                return (_dpapi(row["secret"], False).decode() if WINDOWS_STORAGE
                        else credential_vault.load(row["secret"]))
            except (RuntimeError, ValueError, OSError):
                self.unreadable.add(row["secret"])
                self.revision += 1
                raise ValueError("연결 화면에서 이 계정의 인증 키를 다시 입력하세요.") from None
        if row["id"] not in self.session_keys:
            raise ValueError("연결 화면에서 이 연결의 키를 다시 입력하세요.")
        return self.session_keys[row["id"]]

    def status(self, db, row):
        if row["status"] == "disconnected":
            return "disconnected"
        if row["status"] == "awaiting_pair":
            return bridge.state(db, row["id"])
        if (row["secret"] in self.unreadable or
                (row["needs_secret"] and not row["secret"] and row["id"] not in self.session_keys)):
            return "key_required"
        return row["status"]

    def automatic_target(self, db, conn_id):
        return db.execute("""SELECT c.* FROM automatic_routes r JOIN connections c ON c.id=r.target
                             WHERE r.source=?""", (conn_id,)).fetchone()

    def set_automatic(self, db, data):
        workspace.scope(db, data.get("room"))
        source = _resource(db, data.get("id"))
        if json.loads(source["spec"])["kind"] not in ("manual", "paired") or "target" not in data:
            raise ValueError("자동 실행으로 전환할 수신함 또는 사용자 전달 연결을 선택하세요.")
        if data["target"] is None:
            db.execute("DELETE FROM automatic_routes WHERE source=?", (source["id"],))
        else:
            target = _resource(db, data["target"])
            if (json.loads(target["spec"])["kind"] not in ("http", "mcp", "subscription", "openai")
                    or self.status(db, target) != "verified"):
                raise ValueError("연결 확인을 마친 봇 실행 대상을 선택하세요.")
            if source["status"] == "disconnected":
                raise ValueError("해제된 연결을 복구한 뒤 자동 실행을 지정하세요.")
            db.execute("""INSERT INTO automatic_routes(source,target) VALUES(?,?) ON CONFLICT(source)
                          DO UPDATE SET target=excluded.target""", (source["id"], target["id"]))
        return {"id": source["id"], "target": data["target"]}

    def bots(self, db):
        result = []
        for row in db.execute("""SELECT b.name,b.role,c.* FROM connection_bots b JOIN connections c
                                 ON c.id=b.connection_id ORDER BY b.rowid"""):
            target = self.automatic_target(db, row["id"])
            effective = target or row
            status = self.status(db, effective)
            if row["status"] == "disconnected" or status in ("disconnected", "key_required"):
                continue
            result.append({"name": row["name"], "role": row["role"], "connection_id": effective["id"],
                           "source_id": row["id"], "status":status, **json.loads(effective["spec"])})
        return result

    def describe(self, db, room_id, codex):
        _, channel = workspace.scope(db, room_id)
        bots = {}
        for b in db.execute("SELECT * FROM connection_bots ORDER BY rowid"):
            bots.setdefault(b["connection_id"], []).append({"name": b["name"], "role": b["role"],
                                                           "invited": b["name"] in channel["members"]})
        rows = []
        for row in db.execute("SELECT * FROM connections ORDER BY rowid"):
            target = self.automatic_target(db, row["id"])
            status = self.status(db, row)
            automatic = None
            if target:
                target_status = self.status(db, target)
                automatic = {"id": target["id"], "label": target["label"], "status": target_status,
                             "kind": json.loads(target["spec"])["kind"]}
                if status != "disconnected":
                    status = "automatic" if target_status == "verified" else "offline"
            rows.append({"id": row["id"], "label": row["label"], **json.loads(row["spec"]),
                         "status": status, "detail": row["detail"], "automatic": automatic,
                         "bots": bots.get(row["id"], [])})
        coordinator = db.execute("SELECT connection_id FROM room_coordinators WHERE room=?", (room_id,)).fetchone()
        return {"room": room_id, "room_name": channel["name"], "connections": rows,
                "main_connection": coordinator[0] if coordinator else None, "local_models": LOCAL_MODELS,
                "codex": codex, "runners": subscription.runners(self.data_dir),
                "mcp_servers": outbound_mcp.local_servers(self.data_dir),
                "ssh_aliases": device_setup.ssh_aliases(),
                "secret_storage": ("Windows 사용자 계정으로 암호화해 보관합니다." if WINDOWS_STORAGE else
                                   "사용 가능한 OS 키 저장소에 보관합니다. 저장소가 없으면 허브 실행 중에만 유지됩니다.")}

    def invoke(self, spec, question, context, project, token):
        kind = spec["kind"]
        if kind == "device":
            return devices.call_device({k: spec[k] for k in ("kind","name","role","host","project","action","platform")
                                        if k in spec}, question, context)
        prompt = f"당신은 @{spec['name']}입니다. 맡은 역할: {spec['role']}\n"
        if spec.get("_english"):
            prompt = f"You are @{spec['name']}. Your role is {spec['role']}. Reply in English.\n"
        data = {"agent": spec["name"], "role": spec["role"], "instruction": question, "context": context}
        if kind == "mcp":
            endpoint = {key: spec[key] for key in ("kind", "local", "url", "tool", "field", "args") if key in spec}
            return outbound_mcp.call(endpoint, token, self.data_dir, prompt + json.dumps(data, ensure_ascii=False))
        if kind == "subscription":
            return subscription.call(spec["runner"], prompt + json.dumps(data, ensure_ascii=False),
                                     project, self.data_dir)
        if kind == "openai":
            if spec.get("probe"):
                prompt = "Return exactly the verification code in the instruction. No explanations or punctuation."
                data = {"instruction": question}
            return team._answer(spec, prompt, data, None, token)
        if kind == "http":
            return team._result(team._http(spec, data, token).get("reply"))
        raise ValueError("이 연결은 기존 비서에서 요청을 받아 답합니다.")

    def verified_key(self, spec):
        with closing(self.db()) as db:
            row = _resource(db, spec["connection_id"])
            if self.status(db, row) != "verified":
                raise ValueError("연결 화면에서 이 연결의 상태를 확인하세요.")
            if "source_id" in spec:
                source = _resource(db, spec["source_id"])
                current = self.automatic_target(db, source["id"]) or source
                if source["status"] == "disconnected" or current["id"] != row["id"]:
                    raise ValueError("이 봇의 자동 실행 연결이 변경되었습니다.")
            return self.key(row)

    def dispatch(self, spec, question, context, project):
        return self.invoke(spec, question, context, project, self.verified_key(spec))

    def coordinate(self, spec, system, data, project):
        if spec["kind"] == "openai":
            return team._answer(spec, system, data, None, self.verified_key(spec))
        return self.dispatch(spec, system + "\n" + json.dumps(data, ensure_ascii=False), "", project)

    def models(self, data):
        provider = data.get("provider")
        if data.keys() != {"room", "provider"} or not isinstance(provider, str) or provider not in LOCAL_MODELS:
            raise ValueError("이 PC에서 사용할 모델 서버를 선택하세요.")
        with closing(self.db()) as db:
            workspace.scope(db, data["room"])
        result = team._http({"url": LOCAL_MODELS[provider] + "/models", "timeout_seconds": 5}, None)
        if not isinstance(result.get("data"), list):
            raise ValueError("모델 목록 형식을 확인할 수 없습니다. 모델 ID를 직접 입력하세요.")
        names = {}
        for item in result["data"]:
            name = item.get("id") if isinstance(item, dict) else None
            if isinstance(name, str) and name.isprintable() and 0 < len(name.strip()) <= 200:
                names[name.strip()] = None
        return {"models": list(names)}

    def tools(self, data):
        with closing(self.db()) as db:
            workspace.scope(db, data.get("room"))
        raw = data.get("spec")
        if not isinstance(raw, dict) or raw.get("kind") != "mcp" or raw.keys() - {"kind", "local", "url"}:
            raise ValueError("봇의 MCP 서버를 선택하세요.")
        spec = _mcp_endpoint(raw, self.data_dir)
        return {"tools": outbound_mcp.discover(spec, _bearer(data.get("secret"), spec), self.data_dir)}

    def set_main(self, db, data):
        room_id = workspace.identifier(data.get("room"))
        _, channel = workspace.scope(db, room_id)
        if channel["direct"]:
            raise ValueError("업무 분담 연결은 단체방에서 설정하세요.")
        if "id" not in data:
            raise ValueError("메인 연결을 선택하세요.")
        conn_id = data["id"]
        if conn_id is None:
            db.execute("DELETE FROM room_coordinators WHERE room=?", (room_id,))
        else:
            row = _resource(db, conn_id)
            if json.loads(row["spec"])["kind"] not in ("subscription","openai") or self.status(db,row) != "verified":
                raise ValueError("메인에는 연결을 확인한 구독 실행기 또는 모델 API를 선택하세요.")
            db.execute("""INSERT INTO room_coordinators VALUES(?,?) ON CONFLICT(room) DO UPDATE SET
                       connection_id=excluded.connection_id""", (room_id, conn_id))
        return {"id": conn_id}

    def coordinator(self, db, room_id):
        row = db.execute("""SELECT c.* FROM connections c JOIN room_coordinators rc ON rc.connection_id=c.id
                         WHERE rc.room=?""", (room_id,)).fetchone()
        if row is None:
            return None
        if self.status(db, row) != "verified":
            raise ValueError("이 방의 메인 연결을 복구하거나 다른 연결을 선택하세요.")
        return {**json.loads(row["spec"]), "connection_id":row["id"], "name":"메인", "role":"작업 배정과 결과 종합"}

    def connect(self, data, port):
        room_id = workspace.identifier(data.get("room"))
        conn_id = data.get("id")
        with closing(self.db()) as db:
            workspace.scope(db, room_id)
            if conn_id is None:
                label = workspace.label(data.get("label"), 80)
                spec = _validated(data.get("spec"), self.data_dir)
                if db.execute("SELECT 1 FROM connections WHERE label=?", (label,)).fetchone():
                    raise ValueError("같은 이름의 연결이 있습니다. 기존 연결을 선택하세요.")
                conn_id, old = str(uuid4()), None
            else:
                old = _resource(db, conn_id)
                label, spec = old["label"], json.loads(old["spec"])
                if "spec" in data and data["spec"] != spec:
                    raise ValueError("다른 접속 대상은 새 연결로 추가하세요.")
        kind = spec["kind"]
        token = _bearer(data.get("secret"), spec)
        if token is None and old and old["needs_secret"]:
            token = self.key(old)
        if kind == "paired":
            status, detail = "awaiting_pair", "기존 봇의 MCP 설정에서 연결을 승인하세요."
        elif kind == "manual":
            status, detail = "manual", "원래 앱에서 요청과 답변을 직접 전달합니다."
        elif kind == "mcp":
            outbound_mcp.verify(spec, token, self.data_dir)
            status, detail = "verified", "봇 서버에서 선택한 작업 도구와 입력 형식을 확인했습니다."
        else:
            marker = "BOTZIP-" + secrets.token_hex(5)
            check = (f"Reply with only this code: {marker}" if kind == "openai" else
                     f"도구를 사용하지 말고 확인 문자열 {marker} 만 답하세요.")
            with tempfile.TemporaryDirectory() as empty:
                answer = self.invoke({**spec, "name": "연결확인", "role": "연결 응답 확인", "probe": True},
                                     check, "", Path(empty), token)
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("연결 대상이 빈 응답을 반환했습니다.")
            if kind in ("subscription", "openai") and answer.strip() != marker:
                raise ValueError("실행기가 응답했지만 확인 문자열이 일치하지 않았습니다.")
            status, detail = "verified", "연결 대상에서 실제 응답을 받았습니다."
        result = {"id": conn_id, "label": label, "status": status, "detail": detail}
        with ExitStack() as rollback, closing(self.db()) as db:
            encrypted = None
            if token:
                if old and old["secret"] and not data.get("secret"):
                    encrypted = old["secret"]
                elif WINDOWS_STORAGE:
                    encrypted = _dpapi(token.encode(), True)
                else:
                    encrypted = credential_vault.save(token)
                    if encrypted:
                        rollback.callback(self.release_unused, encrypted)
                    else:
                        detail += " 키 저장소가 없어 허브를 재시작하면 토큰을 다시 입력해야 합니다."
                        result["detail"] = detail
            db.execute("BEGIN IMMEDIATE")
            if old:
                if not db.execute("""UPDATE connections SET status=?,detail=?,secret=?,needs_secret=?,
                                   version=version+1 WHERE id=? AND version=?""",
                                  (status, detail, encrypted, bool(token), conn_id, old["version"])).rowcount:
                    raise ValueError("연결 상태가 바뀌었습니다. 새로고침하세요.")
                if old["secret"] != encrypted:
                    self.retire(db, old["secret"])
            else:
                try:
                    db.execute("""INSERT INTO connections(id,label,spec,status,detail,secret,needs_secret)
                               VALUES(?,?,?,?,?,?,?)""", (conn_id,label,json.dumps(spec, ensure_ascii=False),
                                                           status,detail,encrypted,bool(token)))
                except sqlite3.IntegrityError:
                    raise ValueError("같은 이름의 연결이 이미 있습니다.") from None
            if kind == "paired":
                result.update(bridge.pair(db, conn_id, port))
            db.commit()
            rollback.pop_all()
            if token and not encrypted:
                self.session_keys[conn_id] = token
            else:
                self.session_keys.pop(conn_id, None)
            self.revision += 1
        self.cleanup_retired()
        return result

    def retire(self, db, stored):
        if stored in self.unreadable:
            self.unreadable.discard(stored)
            self.revision += 1
        if not WINDOWS_STORAGE and stored and stored.startswith(credential_vault.PREFIX):
            db.execute("INSERT OR IGNORE INTO retired_credentials VALUES(?)", (stored,))

    def release_unused(self, stored):
        with closing(self.db()) as db, db:
            self.retire(db, stored)
        self.cleanup_retired()

    def cleanup_retired(self):
        if WINDOWS_STORAGE:
            return
        with closing(self.db()) as db:
            for (ref,) in db.execute("SELECT ref FROM retired_credentials LIMIT 16").fetchall():
                try:
                    credential_vault.remove(ref)
                except (OSError, RuntimeError, ValueError):
                    break  # A locked vault can be cleaned on the next connection change.
                with db:
                    db.execute("DELETE FROM retired_credentials WHERE ref=?", (ref,))

    def close_connection(self, data):
        with closing(self.db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            result = self.disconnect(db, data)
        self.cleanup_retired()
        return result

    def disconnect(self, db, data):
        workspace.scope(db, data.get("room"))
        row = _resource(db, data.get("id"))
        conn_id = row["id"]
        self.retire(db, row["secret"])
        if json.loads(row["spec"])["kind"] == "paired":
            bridge.revoke(db, conn_id)
        db.execute("DELETE FROM automatic_routes WHERE source=?", (conn_id,))
        db.execute("""UPDATE turns SET status='error',reply='사용자가 연결을 해제했습니다.'
                   WHERE bot IN (SELECT name FROM connection_bots WHERE connection_id=?)
                   AND status IN ('waiting_agent','waiting_user')""", (conn_id,))
        db.execute("""UPDATE connections SET status='disconnected',detail='연결 해제됨',secret=NULL,
                   needs_secret=0,version=version+1 WHERE id=?""", (conn_id,))
        self.session_keys.pop(conn_id, None)
        return {"id": conn_id, "status": "disconnected"}

    def invite(self, db, data, base, create):
        _, channel = workspace.scope(db, data.get("room"))
        if channel["direct"]:
            raise ValueError("봇 추가와 초대는 단체방에서 할 수 있습니다.")
        name = workspace.label(data.get("name"), 32)
        if not re.fullmatch(r"[\w-]{1,32}", name):
            raise ValueError("봇 이름에는 문자, 숫자, 밑줄, 하이픈만 사용하세요.")
        if create:
            row = _resource(db, data.get("connection"))
            role = workspace.label(data.get("role"), 500)
            if name.casefold() in {n.casefold() for n in base | {"메인"}}:
                raise ValueError("이미 사용 중인 봇 이름입니다.")
            try:
                db.execute("INSERT INTO connection_bots VALUES(?,?,?)", (name, role, row["id"]))
            except sqlite3.IntegrityError:
                raise ValueError("이미 사용 중인 봇 이름입니다.") from None
        else:
            bot = db.execute("SELECT * FROM connection_bots WHERE name=?",(name,)).fetchone()
            if not bot:
                raise ValueError("초대할 봇을 찾을 수 없습니다.")
            name = bot["name"]
            row = _resource(db, bot["connection_id"])
        target = self.automatic_target(db, row["id"])
        if (self.status(db,row) in ("disconnected","key_required")
                or (target and self.status(db, target) != "verified")):
            raise ValueError("연결을 먼저 복구하세요.")
        members = channel["members"]
        if name not in members:
            if len(members) >= 64:
                raise ValueError("이 방의 참여자 수가 한도에 도달했습니다.")
            db.execute("UPDATE rooms SET members=? WHERE id=?", (json.dumps([*members,name]),channel["id"]))
        return {"name": name, "id": row["id"]}

    def manual_reply(self, db, data):
        room_id, turn = workspace.identifier(data.get("room")), workspace.identifier(data.get("turn"))
        reply = workspace.label(data.get("reply"), 16000)
        row = db.execute("""SELECT t.*,c.spec,c.status AS connection_status FROM turns t
                         JOIN connection_bots b ON b.name=t.bot JOIN connections c ON c.id=b.connection_id
                         WHERE t.room_id=? AND t.id=?""", (room_id,turn)).fetchone()
        if not row or json.loads(row["spec"])["kind"] != "manual":
            raise ValueError("이 방에서 직접 전달할 요청을 찾을 수 없습니다.")
        if row["status"] == "done" and row["reply"] == reply:
            return {"id":turn}
        if row["status"] != "waiting_user" or row["connection_status"] == "disconnected":
            raise ValueError("이미 처리했거나 종료한 요청입니다.")
        db.execute("UPDATE turns SET status='done',reply=? WHERE id=?", (reply,turn))
        knowledge.ingest(db,room_id,turn,"reply",reply)
        return {"id":turn}
