"""Trusted setup and connection-scoped Botzip work. The caller owns the transaction."""

import hashlib
import json
from pathlib import Path
import re
import secrets
import sys
import time
from uuid import UUID

import knowledge


INBOX_LIMIT = 8
TOKEN_FORMAT = re.compile(r"[0-9a-f]{64}")
# Evidence is free text. Omit triples containing recognizable credentials or local paths.
PRIVATE_EVIDENCE = re.compile(
    r"(?:[a-z]:[\\/]|\\\\|(?<!\w)(?:~?/|\.\.?/)\w|file://|"
    r"\b[a-f0-9]{64}\b|\b(?:sk-|gh[pousr]_|github_pat_)[\w-]+|"
    r"\bbearer\s+\S+|\b(?:password|secret|token|api[ _-]?key)\b|비밀번호|인증\s*키|접근\s*키|토큰)", re.I)

# Resolve both the assignment and the room invitation at the time of each call.
SCOPED_TURNS = """
    FROM turns AS t
    JOIN connection_bots AS b ON b.name COLLATE BINARY = t.bot
    JOIN rooms AS r ON r.id = t.room_id
    WHERE b.connection_id = ?
      AND EXISTS (SELECT 1 FROM json_each(r.members) AS m
                  WHERE m.type = 'text' AND m.value COLLATE BINARY = b.name)
      AND (t.relay_room IS NULL OR t.deadline > CAST(strftime('%s','now') AS INTEGER) OR t.status != 'waiting_agent')
"""


class BridgeError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class InvalidCredential(PermissionError):
    status = 401

    def __init__(self):
        super().__init__("연결 키가 유효하지 않습니다. 연결 설정을 확인하세요.")


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS bridge_agents (
        name TEXT PRIMARY KEY NOT NULL, token_hash BLOB UNIQUE NOT NULL,
        connected_at INTEGER
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS bridge_replies (
        turn INTEGER PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
        connection_id TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS managed_relays(
        room INTEGER PRIMARY KEY REFERENCES rooms(id), owner TEXT NOT NULL REFERENCES connections(id),
        bot TEXT NOT NULL, pair_hash BLOB NOT NULL, service TEXT NOT NULL, mode TEXT NOT NULL,
        target TEXT NOT NULL, google_key TEXT, secret BLOB
    )""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS managed_relay_private_target
                  ON managed_relays(mode,target) WHERE mode IN ('sheets','cue')""")
    if "delegate" not in {row[1] for row in db.execute("PRAGMA table_info(managed_relays)")}:
        db.execute("ALTER TABLE managed_relays ADD COLUMN delegate INTEGER NOT NULL DEFAULT 0")


def pair(db, name, port):
    """An explicit setup click issues a config or replaces a pending credential."""
    try:
        if not isinstance(name, str):
            raise ValueError
        UUID(name)
    except ValueError:
        raise BridgeError(400, "연결 ID를 확인하세요.") from None
    if type(port) is not int or not 1 <= port <= 65535:
        raise BridgeError(400, "봇집의 로컬 포트 번호를 확인하세요.")
    token = secrets.token_hex(32)
    digest = hashlib.sha256(token.encode("ascii")).digest()
    changed = db.execute("""INSERT INTO bridge_agents(name,token_hash) VALUES (?,?)
        ON CONFLICT(name) DO UPDATE SET token_hash=excluded.token_hash
        WHERE bridge_agents.connected_at IS NULL""", (name, digest))
    if not changed.rowcount:
        raise BridgeError(409, "이미 연결했습니다. 설정을 다시 발급하려면 먼저 연결을 해제하세요.")
    server = {"command": str(Path(sys.executable).absolute()),
              "args": [str(Path(__file__).resolve().with_name("bridge_stdio.py"))],
              "env": {"BOTZIP_BRIDGE_PORT": str(port), "BOTZIP_BRIDGE_TOKEN": token}}
    return {"state": "awaiting_pair", "config": {"mcpServers": {"botzip-" + name: server}}}


def revoke(db, connection_id):
    db.execute("DELETE FROM bridge_agents WHERE name=?", (connection_id,))


def state(db, name):
    row = db.execute("SELECT connected_at FROM bridge_agents WHERE name=?", (name,)).fetchone()
    return "paired" if row and row[0] is not None else "awaiting_pair"


def _evidence(db, room_id, snapshot):
    try:
        facts = json.loads(snapshot)
    except (ValueError, TypeError, RecursionError):
        return []
    if not isinstance(facts, list):
        return []
    selected = []
    for fact in facts[:knowledge.EVIDENCE_LIMIT]:
        if not isinstance(fact, dict) or fact.get("source") not in ("body", "reply"):
            continue
        if any(type(fact.get(k)) is not int or not 0 < fact[k] < 2**63 for k in ("id", "turn")):
            continue
        fields = [fact.get(k) for k in knowledge.FIELDS]
        if any(not isinstance(s, str) or not 1 <= len(s) <= 160 or not s.isprintable()
               or PRIVATE_EVIDENCE.search(s) for s in fields):
            continue
        source = db.execute("""SELECT 1 FROM facts f JOIN turns t ON t.id=f.turn
                            WHERE f.id=? AND f.turn=? AND f.source=? AND t.room_id=?""",
                            (fact["id"], fact["turn"], fact["source"], room_id)).fetchone()
        if source:
            selected.append({k: fact[k] for k in knowledge.COLUMNS})
    return selected


MANAGED_ROOM_FILTER = " AND t.relay_room IS NULL AND NOT EXISTS (SELECT 1 FROM managed_relays mr WHERE mr.room=t.room_id AND mr.owner=b.connection_id)"


def _inbox(db, owner, payload, exclude_managed=False):
    limit = payload.get("limit", INBOX_LIMIT)
    room = payload.get("room")
    if payload.keys() - {"limit", "room"} or type(limit) is not int or not 1 <= limit <= INBOX_LIMIT:
        raise BridgeError(400, "한 번에 받을 요청 수는 1~8개입니다.")
    if "room" in payload and (type(room) is not int or not 0 < room < 2**63):
        raise BridgeError(400, "대화방 번호를 확인하세요.")
    rows = db.execute("""SELECT t.id, t.bot, substr(b.role,1,500), substr(t.body,1,4000),
                         t.room_id, substr(t.evidence,1,65536) """ +
                      SCOPED_TURNS + " AND t.status='waiting_agent' AND (? IS NULL OR COALESCE(t.relay_room,t.room_id)=?)"
                      + (MANAGED_ROOM_FILTER if exclude_managed else "") +
                      " ORDER BY t.id LIMIT ?", (owner, room, room, limit))
    items = []
    for turn, bot, role, body, room_id, snapshot in rows:
        address = "@" + bot
        parts = body.split(maxsplit=1)
        text = parts[1] if len(parts) == 2 and parts[0] == address else body
        items.append({"turn": turn, "bot": bot, "address": address, "role": role, "text": text,
                      "evidence": _evidence(db, room_id, snapshot)})
    return {"items": items}


def _reply(db, owner, payload, exclude_managed=False):
    turn, reply = payload.get("turn"), payload.get("reply")
    failed = payload.get("failed", False)
    if payload.keys() - {"turn", "reply", "failed"} or type(failed) is not bool or type(turn) is not int or not 0 < turn < 2**63:
        raise BridgeError(400, "답변할 요청 번호와 답변 내용을 입력하세요.")
    if not isinstance(reply, str) or not 1 <= len(reply.strip()) <= 4000:
        raise BridgeError(400, "답변은 1~4,000자로 입력하세요.")
    reply = reply.strip()
    try:
        reply.encode("utf-8")
    except UnicodeEncodeError:
        raise BridgeError(400, "답변의 문자 인코딩을 확인하세요.") from None
    status = "error" if failed else "done"
    row = db.execute("SELECT t.room_id, t.status, t.reply " + SCOPED_TURNS
        + (MANAGED_ROOM_FILTER if exclude_managed else "") + """
        AND t.id=? AND (t.status='waiting_agent' OR
            (t.status IN ('done','error') AND EXISTS (SELECT 1 FROM bridge_replies AS br
             WHERE br.turn=t.id AND br.connection_id=b.connection_id)))""", (owner, turn)).fetchone()
    if row is None:
        raise BridgeError(404, "답변할 수 있는 요청을 찾을 수 없습니다.")
    if row[1] == "waiting_agent":
        db.execute("UPDATE turns SET status=?,reply=? WHERE id=?", (status, reply, turn))
        db.execute("INSERT INTO bridge_replies(turn,connection_id) VALUES (?,?)", (turn, owner))
        if not failed:
            knowledge.ingest(db, row[0], turn, "reply", reply)
    elif row[1] != status or row[2] != reply:
        raise BridgeError(409, "이 요청에는 이미 다른 답변이 있습니다.")
    return {"turn": turn, "status": status}


def handle(db, token, operation, payload, *, exclude_managed=False):
    if not isinstance(token, str) or not TOKEN_FORMAT.fullmatch(token):
        raise InvalidCredential()
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT name,connected_at FROM bridge_agents WHERE token_hash=?",
                     (hashlib.sha256(token.encode("ascii")).digest(),)).fetchone()
    if row is None:
        raise InvalidCredential()
    if not isinstance(payload, dict):
        raise BridgeError(400, "JSON 객체를 보내 주세요.")
    if operation == "inbox":
        result = _inbox(db, row[0], payload, exclude_managed)
    elif operation == "reply":
        result = _reply(db, row[0], payload, exclude_managed)
    elif operation == "hello" and not payload:
        result = {"state": "paired"}
    elif operation == "hello":
        raise BridgeError(400, "연결 확인에는 빈 JSON 객체를 보내 주세요.")
    else:
        raise BridgeError(404, "지원하지 않는 연결 요청입니다.")
    if row[1] is None:
        db.execute("UPDATE bridge_agents SET connected_at=? WHERE name=?", (int(time.time()), row[0]))
    return result
