"""Hub-owned provider workers. Call only from the trusted local UI or hub.

Create one ManagedRelay per Room (hub instance), call restore() at startup,
and stop() at shutdown. configure(data, port) takes:

  service, mode, room (int, current group or target DM), consent (true)
  optional: bot (existing or new bot name), connection_id (existing paired ID),
            delegate (allow main assignments in invited rooms and join current group)
  sheets: sheet (document ID), google_key (private absolute local JSON path),
          optional install_google_auth (true authorizes private dependency install)
  cue: task (Manus task ID), secret (API key)
  gateway: url (authorized adapter base), secret (bearer token)

Services: 피클/Pickle, Muse, Grok Bot/Grok, and dots use sheets; Cue/큐 uses cue;
vooy and 키링 use sheets or gateway; Instinct uses gateway. Sheets requires a
dedicated, private Tasks tab and an independently configured agent schedule.
Workers receive direct requests and main assignments from invited rooms in the same project. First adoption
requires an empty external inbox in that DM. The hub's external bearer routes
must exclude saved pairs of (room, owner) from managed_relays; the trusted
in-process session still calls the shared bridge inbox and reply functions.
Use a dedicated Manus task for Cue.

configure returns {service, mode, room, bot, connection_id, status, persistent,
detail}. room is the DM ID. status() returns {"relays": [same summary, ...]}.
Statuses: running, stopped, key_required, error. running means polling locally.
detail is a sanitized message or None. persistent means settings can be restored
without token re-entry, subject to the OS vault and the Google key remaining
accessible. Omit secret to reuse a saved key. ValueError messages are UI safe.
"""

from contextlib import closing
from dataclasses import dataclass
import importlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import agent_relay
import bridge
import connections
import credential_vault
import workspace


POLL_SECONDS = 10
GOOGLE_AUTH = "google-auth[requests]==2.63.3"
GOOGLE_INSTALL_LOCK = threading.Lock()
SERVICES = {
    "피클": ("피클", "sheets"), "pickle": ("피클", "sheets"),
    "muse": ("Muse", "sheets"), "grok bot": ("Grok Bot", "sheets"),
    "grok": ("Grok Bot", "sheets"), "dots": ("dots", "sheets"),
    "cue": ("Cue", "cue"), "큐": ("Cue", "cue"),
    "vooy": ("vooy", "gateway"), "키링": ("키링", "gateway"),
    "instinct": ("Instinct", "gateway"),
}
FIELDS = {"sheets": {"sheet", "google_key", "install_google_auth"},
          "cue": {"task", "secret"}, "gateway": {"url", "secret"}}
PAIR_LOST = "개인톡과 기존 수신함 연결을 확인하세요."
POLL_ERROR = "외부 응답을 확인하지 못했습니다. 연결 설정과 제공자 상태를 확인하세요."
KEY_REQUIRED = "연결 화면에서 이 연결의 키를 다시 입력하세요."


def _google_auth(key, data_dir, install=False):
    # Only this hub loads the optional wheel target. Never modify Python's site-packages.
    target = data_dir / ("relay-google-auth-" + GOOGLE_AUTH.split("==")[1] + "-" + sys.implementation.cache_tag)
    with GOOGLE_INSTALL_LOCK:
        def activate():
            if str(target) not in sys.path:
                sys.path.append(str(target))
                importlib.invalidate_caches()

        if target.is_dir():
            activate()
        try:
            return agent_relay.google_credentials(key)
        except Exception:
            try:
                importlib.import_module("google.auth.transport.requests")
                importlib.import_module("google.oauth2.service_account")
            except ImportError:
                pass
            else:
                raise ValueError("비공개 Google 서비스 계정 키 파일을 확인하세요.") from None
        if not install:
            raise ValueError("Google 인증 모듈 설치에 동의하거나 허브에 포함된 모듈을 사용하세요.")
        try:
            with tempfile.TemporaryDirectory(prefix=".relay-deps-", dir=data_dir) as staging:
                staged = Path(staging) / "wheels"
                subprocess.run(
                    [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                     "install", "--no-input", "--no-cache-dir", "--no-compile", "--only-binary=:all:",
                     "--index-url", "https://pypi.org/simple", "--target", str(staged), GOOGLE_AUTH],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env={**os.environ, "PIP_CONFIG_FILE": os.devnull}, timeout=90, check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if not target.exists():
                    staged.rename(target)
            activate()
        except (OSError, subprocess.SubprocessError):
            raise ValueError("허브 전용 Google 인증 모듈을 설치하지 못했습니다.") from None
        try:
            return agent_relay.google_credentials(key)
        except Exception:
            raise ValueError("Google 인증 모듈과 비공개 서비스 계정 키 파일을 확인하세요.") from None


def _agent(mode, target, key, data_dir, install=False):
    if mode == "sheets":
        sheet = agent_relay.GoogleSheet(target, None)
        sheet.authorization = _google_auth(key, data_dir, install)
        return agent_relay.SheetAgent(sheet)
    if mode == "gateway":
        return agent_relay.GatewayAgent(target, {"Authorization": "Bearer " + key})

    def manus(path, payload=None):
        data = agent_relay.exchange("https://api.manus.ai/v2/" + path, {"x-manus-api-key": key}, payload)
        if data.get("ok") is not True:
            raise RuntimeError("Manus가 요청 결과를 확인해 주지 않았습니다.")
        return data

    return agent_relay.CueAgent(manus, target)


def _inputs(data):
    if not isinstance(data, dict) or data.get("consent") is not True:
        raise ValueError("선택한 개인톡 요청을 외부 제공자에 보내는 데 동의해야 합니다.")
    service = SERVICES.get(workspace.label(data.get("service"), 24).casefold())
    mode = data.get("mode")
    if not service or (mode != service[1] and not (service[0] in ("vooy", "키링") and mode == "sheets")):
        raise ValueError("지원하는 서비스와 연결 방식을 선택하세요.")
    name = service[0]
    if (type(data.get("delegate", False)) is not bool or
            data.keys() - {"service", "mode", "room", "consent", "bot", "connection_id", "delegate"} - FIELDS[mode]):
        raise ValueError("선택한 연결 방식의 입력값을 확인하세요.")
    if mode == "sheets":
        target = workspace.label(data.get("sheet"), 150)
        path = Path(workspace.label(data.get("google_key"), 4096)).expanduser()
        try:
            if not path.is_absolute():
                raise ValueError
            path = path.resolve(strict=True)
            info = path.stat()
            if (not path.is_file() or info.st_size > 64 * 1024
                    or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
                raise ValueError
        except (OSError, RuntimeError, ValueError):
            raise ValueError("허브 PC에서 사용자만 읽을 수 있는 Google 키 파일 경로를 지정하세요.") from None
        return name, mode, target, str(path)
    target = workspace.label(data.get("task" if mode == "cue" else "url"), 2048)
    if mode == "gateway":
        try:
            if re.search(r"[\x00-\x20\x7f\\?#]", target):
                raise ValueError
            parts = urlsplit(target)
            if parts.port == 0 or "@" in parts.netloc:
                raise ValueError
            agent_relay.GatewayAgent(target, {})
        except ValueError:
            raise ValueError("승인된 게이트웨이의 HTTPS 또는 로컬 주소를 확인하세요.") from None
        target = target.rstrip("/")
    key = data.get("secret")
    if key is not None and (not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,8192}", key)):
        raise ValueError("인증 키 형식을 확인하세요.")
    return name, mode, target, key


class _ScopedSession:
    """Worker transport using bridge callbacks without minting a new bearer."""

    def __init__(self, hub, row):
        self.hub, self.row = hub, row
        self.token = f"managed:{row['owner']}:{row['room']}:{row['pair_hash'].hex()}"

    def validate(self, db):
        row = self.row
        valid = db.execute("""
            SELECT 1 FROM rooms r JOIN connection_bots b ON b.name COLLATE BINARY=r.direct
            JOIN connections c ON c.id=b.connection_id JOIN bridge_agents a ON a.name=c.id
            WHERE r.id=? AND c.id=? AND b.name COLLATE BINARY=? AND a.token_hash=?
              AND a.connected_at IS NOT NULL AND c.status='awaiting_pair'
              AND json_extract(c.spec,'$.kind')='paired'
              AND EXISTS (SELECT 1 FROM json_each(r.members) WHERE value COLLATE BINARY=b.name)
              AND NOT EXISTS (SELECT 1 FROM automatic_routes WHERE source=c.id)
            """, (row["room"], row["owner"], row["bot"], row["pair_hash"])).fetchone()
        if not valid:
            raise PermissionError(PAIR_LOST)

    def post(self, operation, payload):
        row = self.row
        with closing(self.hub.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.validate(db)
            if operation == "inbox" and payload.get("room") == row["room"]:
                return bridge._inbox(db, row["owner"], payload)
            if operation == "reply" and db.execute(
                "SELECT 1 FROM turns WHERE id=? AND COALESCE(relay_room,room_id)=? AND bot COLLATE BINARY=?",
                (workspace.identifier(payload.get("turn")), row["room"], row["bot"]),
            ).fetchone():
                return bridge._reply(db, row["owner"], payload)
            raise PermissionError(PAIR_LOST)


@dataclass
class _Run:
    stop: threading.Event
    thread: threading.Thread = None
    state: tuple = ("running", None)


class ManagedRelay:
    def __init__(self, room):
        self.hub = room
        self.data_dir = Path(room.database).resolve().parent
        self._mutex = threading.Lock()
        self._runs = {}
        self._state = {}
        self._keys = {}

    def _summary(self, row):
        run = self._runs.get(row["room"])
        state, detail = self._state.get(row["room"], run.state if run else ("stopped", None))
        return dict(service=row["service"], mode=row["mode"], room=row["room"], bot=row["bot"],
                    connection_id=row["owner"], status=state, detail=detail, delegate=bool(row["delegate"]),
                    persistent=row["mode"] == "sheets" or row["secret"] is not None)

    def status(self):
        with self._mutex, closing(self.hub.connect()) as db:
            return {"relays": [self._summary(row) for row in db.execute("SELECT * FROM managed_relays ORDER BY room")]}

    def routes(self, db):
        # Read a snapshot without taking the configuration lock inside a DB transaction.
        routes = {}
        for row in db.execute("""SELECT m.*, r.project_id FROM managed_relays m
                                 JOIN rooms r ON r.id=m.room WHERE m.delegate=1"""):
            if self._summary(row)["status"] != "running":
                continue
            try:
                _ScopedSession(self.hub, row).validate(db)
            except PermissionError:
                continue
            routes.setdefault(row["bot"], {})[row["project_id"]] = row["room"]
        return routes

    def _pair(self, db, data, service, port):
        project, channel = workspace.scope(db, data.get("room"))
        direct = channel["direct"]
        owner = data.get("connection_id")
        if owner is not None and not isinstance(owner, str):
            raise ValueError("기존 수신함 연결 ID를 확인하세요.")
        aliases = {alias.replace(" ", "-") for alias, (name, _) in SERVICES.items() if name == service}
        default_bot = service.replace(" ", "-")
        if not direct and "bot" not in data:
            candidates = [row["name"] for row in db.execute("SELECT name,connection_id FROM connection_bots")
                          if row["name"].casefold() in aliases
                          and (owner is None or row["connection_id"] == owner)]
            if len(candidates) > 1:
                raise ValueError("이 서비스에 사용할 기존 봇을 선택하세요.")
            if candidates:
                default_bot = candidates[0]
        bot = workspace.label(data.get("bot", direct or default_bot), 32)
        if direct and (direct != bot or ("bot" not in data and not owner and direct.casefold() not in aliases)):
            raise ValueError("선택한 서비스와 개인톡의 봇을 확인하세요.")
        if not re.fullmatch(r"[\w-]{1,32}", bot) or bot.casefold() in {
            "메인", *(item["name"].casefold() for item in self.hub.team.roster())
        }:
            raise ValueError("사용할 수 있는 봇 이름을 지정하세요.")
        current = db.execute("SELECT * FROM connection_bots WHERE name=?", (bot,)).fetchone()
        if current:
            bot = current["name"]
            if owner is not None and owner != current["connection_id"]:
                raise ValueError("이미 다른 연결을 사용하는 봇입니다.")
            owner = current["connection_id"]
        labeled = db.execute("SELECT * FROM connections WHERE label=?", (service,)).fetchone()
        if owner is None and labeled:
            owner = labeled["id"]
        if owner is not None:
            conn = db.execute("SELECT * FROM connections WHERE id=?", (owner,)).fetchone()
            if (not conn or conn["status"] != "awaiting_pair" or json.loads(conn["spec"])["kind"] != "paired"
                    or self.hub.connections.automatic_target(db, owner)):
                raise ValueError("활성 상태의 기존 수신함 연결을 선택하세요.")
        else:
            owner = str(uuid4())
            db.execute("""INSERT INTO connections(id,label,spec,status,detail,needs_secret)
                          VALUES(?,?,?,'awaiting_pair',?,0)""",
                       (owner, service, json.dumps({"kind": "paired", "service": service}, ensure_ascii=False),
                        "허브에서 개인톡 작업을 전달합니다."))
        if not db.execute("SELECT 1 FROM bridge_agents WHERE name=?", (owner,)).fetchone():
            bridge.pair(db, owner, port)
        db.execute("UPDATE bridge_agents SET connected_at=? WHERE name=? AND connected_at IS NULL",
                   (int(time.time()), owner))
        fingerprint = db.execute("SELECT token_hash FROM bridge_agents WHERE name=?", (owner,)).fetchone()[0]
        if not current:
            db.execute("INSERT INTO connection_bots VALUES(?,?,?)", (bot, "외부 개인 비서", owner))
        dm = workspace.open_direct(db, {"project": project["id"], "name": bot}, {bot})["id"]
        return owner, bot, dm, fingerprint

    def _load_key(self, row):
        stored = row["secret"]
        try:
            if stored is not None:
                return (connections._dpapi(stored, False).decode() if connections.WINDOWS_STORAGE
                        else credential_vault.load(stored))
        except (OSError, RuntimeError, ValueError):
            raise ValueError(KEY_REQUIRED) from None
        if row["room"] not in self._keys:
            raise ValueError(KEY_REQUIRED)
        return self._keys[row["room"]]

    def configure(self, data, port):
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("허브의 로컬 포트 번호를 확인하세요.")
        service, mode, target, key = _inputs(data)
        with self._mutex:
            agent = (_agent(mode, target, key, self.data_dir, data.get("install_google_auth") is True)
                     if mode == "sheets" else None)
            if mode == "sheets":
                try:
                    agent.sheet.read()
                except Exception:
                    raise ValueError("Google 인증, 시트 권한 및 Tasks 탭의 A:H 제목을 확인하세요.") from None
            with closing(self.hub.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                owner, bot, dm, fingerprint = self._pair(db, data, service, port)
                row = db.execute("SELECT * FROM managed_relays WHERE room=?", (dm,)).fetchone()
                if not row and db.execute("SELECT 1 FROM turns WHERE room_id=? AND status='waiting_agent'", (dm,)).fetchone():
                    raise ValueError("개인톡에서 기존 외부 요청을 마친 뒤 허브 릴레이를 연결하세요.")
                if row and (row["owner"], row["pair_hash"], row["service"], row["mode"], row["target"],
                            row["google_key"]) != (owner, fingerprint, service, mode, target,
                                                  key if mode == "sheets" else None):
                    raise ValueError("이 개인톡에 이미 저장된 연결 대상이 있습니다.")
                run = self._runs.get(dm)
                if run and run.stop.is_set() and run.thread.is_alive():
                    raise ValueError("이전 작업이 종료된 뒤 다시 연결하세요.")
                if mode in ("cue", "sheets") and db.execute(
                    "SELECT 1 FROM managed_relays WHERE mode=? AND target=? AND room<>?", (mode, target, dm)
                ).fetchone():
                    raise ValueError("다른 개인톡이 이미 이 작업함을 사용하고 있습니다.")
                stored = row["secret"] if row else None
                if mode != "sheets":
                    if (row and stored is not None) or dm in self._keys or key is None:
                        previous = self._load_key(row) if row else None
                        if previous is None or (key is not None and key != previous):
                            raise ValueError("기존 인증 키를 확인하세요.")
                        key = previous
                    elif stored is None:
                        try:
                            stored = (connections._dpapi(key.encode(), True) if connections.WINDOWS_STORAGE
                                      else credential_vault.save(key))
                        except (OSError, RuntimeError, ValueError):
                            raise ValueError("OS 키 저장소를 사용할 수 없습니다.") from None
                    agent = _agent(mode, target, key, self.data_dir)
                if not row or stored != row["secret"]:
                    db.execute("""INSERT INTO managed_relays(room,owner,bot,pair_hash,service,mode,target,google_key,secret)
                                  VALUES(?,?,?,?,?,?,?,?,?)
                                  ON CONFLICT(room) DO UPDATE SET secret=excluded.secret""",
                               (dm, owner, bot, fingerprint, service, mode, target,
                                key if mode == "sheets" else None, stored))
                if "delegate" in data:
                    db.execute("UPDATE managed_relays SET delegate=? WHERE room=?", (data["delegate"], dm))
                    if data["delegate"] and dm != data["room"]:
                        self.hub.connections.invite(db, {"room": data["room"], "name": bot}, set(), False)
                    if not data["delegate"]:
                        db.execute("""UPDATE turns SET status='error',reply='메인 배정이 해제되었습니다.'
                                      WHERE relay_room=? AND status='waiting_agent'""", (dm,))
                row = db.execute("SELECT * FROM managed_relays WHERE room=?", (dm,)).fetchone()
                _ScopedSession(self.hub, row).validate(db)
            if mode != "sheets" and stored is None:
                self._keys[dm] = key
            self._start(row, agent)
            return self._summary(row)

    def _start(self, row, agent):
        dm = row["room"]
        if dm in self._runs and self._runs[dm].thread.is_alive():
            return
        run = _Run(threading.Event())
        self._state.pop(dm, None)
        session = _ScopedSession(self.hub, row)

        def poll():
            try:
                path = Path(self.hub.database).with_suffix(".managed-relay.sqlite3")
                with closing(agent_relay.locks(path)) as db:
                    worker = agent_relay.Worker(session, db, dm, agent)
                    while not run.stop.is_set():
                        try:
                            worker.tick()
                            run.state = ("running", None)
                        except PermissionError:
                            run.state = ("error", PAIR_LOST)
                            return
                        except Exception:
                            run.state = ("error", POLL_ERROR)
                        run.stop.wait(POLL_SECONDS)
            except (OSError, sqlite3.Error):
                run.state = ("error", "허브의 로컬 릴레이 상태 DB를 확인하세요.")

        run.thread = threading.Thread(target=poll, name=f"botzip-relay-{dm}", daemon=True)
        self._runs[dm] = run
        run.thread.start()

    def restore(self):
        with self._mutex, closing(self.hub.connect()) as db:
            for row in db.execute("SELECT * FROM managed_relays").fetchall():
                run = self._runs.get(row["room"])
                if run and run.thread.is_alive():
                    continue
                try:
                    _ScopedSession(self.hub, row).validate(db)
                    key = row["google_key"] if row["mode"] == "sheets" else self._load_key(row)
                    self._start(row, _agent(row["mode"], row["target"], key, self.data_dir))
                except PermissionError:
                    self._state[row["room"]] = ("error", PAIR_LOST)
                except ValueError as error:
                    message = str(error)
                    self._state[row["room"]] = ("key_required" if message == KEY_REQUIRED else "error", message)

    def stop(self):
        with self._mutex:
            deadline = time.monotonic() + 1
            for dm, run in self._runs.items():
                run.stop.set()
                self._state[dm] = ("stopped", None)
            for run in self._runs.values():
                run.thread.join(max(0, deadline - time.monotonic()))
