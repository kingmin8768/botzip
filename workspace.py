"""Project and room settings in the same SQLite database as their conversations."""

import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata

from team import CODEX, FOLDER


DEFAULT_MEMBERS = json.dumps([FOLDER, CODEX], ensure_ascii=False)


def identifier(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("올바른 항목을 선택하세요.")
    return value


def label(value, limit, required=True):
    if not isinstance(value, str):
        raise ValueError("텍스트 값을 입력하세요.")
    value = unicodedata.normalize("NFC", value.strip())
    if len(value) > limit or (required and not value) or "\0" in value:
        raise ValueError(f"입력 길이를 확인하세요. 최대 {limit}자입니다.")
    value.encode("utf-8")
    return value


def directory(value):
    path = Path(label(value, 4096)).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("이 PC에서 열 수 있는 절대 폴더 경로를 입력하세요.")
    return str(path.resolve())


def install(db, initial):
    db.execute("""CREATE TABLE IF NOT EXISTS projects (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, focus TEXT NOT NULL,
        primary_path TEXT NOT NULL, trusted TEXT NOT NULL, reference TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS rooms (
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL COLLATE NOCASE, focus TEXT NOT NULL, UNIQUE(project_id,name))""")
    db.execute("""INSERT OR IGNORE INTO projects VALUES (1,?, '', ?, '[]', '[]')""",
               (initial.name or str(initial), str(initial)))
    columns = {r["name"] for r in db.execute("PRAGMA table_info(rooms)")}
    if "members" not in columns:
        db.execute(f"ALTER TABLE rooms ADD COLUMN members TEXT NOT NULL DEFAULT '{DEFAULT_MEMBERS}'")
    if "direct" not in columns:
        db.execute("ALTER TABLE rooms ADD COLUMN direct TEXT")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS direct_room_by_bot
                  ON rooms(project_id,direct) WHERE direct IS NOT NULL""")
    db.execute("INSERT OR IGNORE INTO rooms(id,project_id,name,focus,members) VALUES (1,1,'프로젝트 대화방','',?)",
               (DEFAULT_MEMBERS,))


def upgrade_builtin(db):
    # The first schema stored the built-in names in the column default. Later
    # projects must supply members explicitly since that default never changes.
    if db.execute("PRAGMA user_version").fetchone()[0]:
        return
    db.execute("PRAGMA user_version=1")
    default = next(col["dflt_value"] for col in db.execute("PRAGMA table_info(rooms)") if col["name"] == "members")
    if not default or not default.startswith("'[") or not default.endswith("]'"):
        return
    names = json.loads(default[1:-1])
    if len(names) != 2 or names[0] != FOLDER or not isinstance(names[1], str) or not names[1].strip():
        return
    old = names[1]
    if old in (FOLDER, CODEX, "메인"):
        return
    # Never merge a user's bot, its conversations or its delegated work.
    conflict = f"기존 봇과 이름이 겹칩니다. 이전 버전에서 {CODEX} 이름을 확인하세요."
    if db.execute("""SELECT 1 FROM connection_bots WHERE name IN (?,?)
                     UNION ALL SELECT 1 FROM rooms WHERE direct=?
                     UNION ALL SELECT 1 FROM turns WHERE bot=?
                     UNION ALL SELECT 1 FROM tasks WHERE agent=? LIMIT 1""", (old, CODEX, CODEX, CODEX, CODEX)).fetchone():
        raise ValueError(conflict)
    for room in db.execute("SELECT id,project_id,members,direct FROM rooms").fetchall():
        members = json.loads(room["members"])
        if CODEX in members:
            raise ValueError(conflict)
        if old in members:
            members = [CODEX if name == old else name for name in members]
            db.execute("UPDATE rooms SET members=? WHERE id=?", (json.dumps(members, ensure_ascii=False), room["id"]))
        if room["direct"] == old:
            title = direct_title(db, room["project_id"], CODEX)
            db.execute("UPDATE rooms SET name=?,direct=? WHERE id=?", (title, CODEX, room["id"]))
    db.execute("UPDATE turns SET bot=? WHERE bot=?", (CODEX, old))
    db.execute("UPDATE tasks SET agent=? WHERE agent=?", (CODEX, old))


def unpack(row):
    return {"id": row["id"], "name": row["name"], "focus": row["focus"],
            "primary": row["primary_path"], "trusted": json.loads(row["trusted"]),
            "reference": json.loads(row["reference"])}


def display_body(text, bot, direct):
    # Only the leading address in a group is routing syntax. Keep the stored
    # text, quoted evidence and messages in direct chats intact.
    if bot == CODEX and not direct and text.startswith("@"):
        return re.sub(r"^@\S+(?=\s)", "@" + CODEX, text)
    return text


def projects(db):
    grouped = {p["id"]: {**unpack(p), "rooms": []} for p in db.execute("SELECT * FROM projects ORDER BY id")}
    for room in db.execute("""SELECT r.*, t.created, t.bot,
                              substr(CASE WHEN t.reply='' THEN t.body ELSE t.reply END,1,140) AS preview,
                              t.reply!='' AS answered
                              FROM rooms r LEFT JOIN turns t ON t.id=(
                                  SELECT id FROM turns WHERE room_id=r.id ORDER BY id DESC LIMIT 1)
                              ORDER BY r.id"""):
        preview = None if room["created"] is None else {
            "text": room["preview"] if room["answered"] else display_body(
                room["preview"], room["bot"], room["direct"]),
            "created": room["created"],
            "author": room["bot"] if room["answered"] else "나",
        }
        grouped[room["project_id"]]["rooms"].append({
            "id": room["id"], "name": room["direct"] or room["name"], "focus": room["focus"],
            "members": json.loads(room["members"]), "direct": room["direct"], "preview": preview,
        })
    return list(grouped.values())


def scope(db, room):
    row = db.execute("SELECT * FROM rooms WHERE id=?", (identifier(room),)).fetchone()
    if row is None:
        raise ValueError("대화방을 찾을 수 없습니다.")
    project = db.execute("SELECT * FROM projects WHERE id=?", (row["project_id"],)).fetchone()
    return unpack(project), {**dict(row), "name": row["direct"] or row["name"],
                             "members": json.loads(row["members"])}


def open_direct(db, data, available):
    project = identifier(data.get("project"))
    if not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
        raise ValueError("프로젝트를 찾을 수 없습니다.")
    bot = label(data.get("name"), 32)
    existing = db.execute("SELECT id FROM rooms WHERE project_id=? AND direct=?", (project, bot)).fetchone()
    if existing:
        return {"id": existing["id"]}
    if bot == "메인" or bot not in available:
        raise ValueError("개인톡을 열 수 있는 봇을 선택하세요.")
    name = direct_title(db, project, bot)
    room = db.execute("INSERT INTO rooms(project_id,name,focus,members,direct) VALUES(?,?,'',?,?)",
                      (project, name, json.dumps([bot], ensure_ascii=False), bot)).lastrowid
    return {"id": room}


def direct_title(db, project, bot):
    # Room titles are unique within a project. Use the bot name separately for display.
    name = "@" + bot
    suffix = 1
    while db.execute("SELECT 1 FROM rooms WHERE project_id=? AND name=?", (project, name)).fetchone():
        suffix += 1
        name = f"@{bot} ({suffix})"
    return name


def save_project(db, data):
    name = label(data.get("name"), 80)
    focus = label(data.get("focus", ""), 1500, required=False)
    primary = directory(data.get("primary"))
    seen = {os.path.normcase(primary)}
    groups = []
    for group in ("trusted", "reference"):
        values = data.get(group, [])
        if not isinstance(values, list) or len(values) > 16:
            raise ValueError("폴더는 유형별로 최대 16개까지 지정하세요.")
        paths = [directory(path) for path in values]
        for path in paths:
            key = os.path.normcase(path)
            if key in seen:
                raise ValueError("동일한 폴더는 한 번만 지정하세요.")
            seen.add(key)
        groups.append(json.dumps(paths, ensure_ascii=False))
    fields = (name, focus, primary, *groups)
    try:
        if "id" in data:
            project = identifier(data["id"])
            if not db.execute("""UPDATE projects SET name=?,focus=?,primary_path=?,trusted=?,reference=?
                                 WHERE id=?""", (*fields, project)).rowcount:
                raise ValueError("프로젝트가 없습니다.")
            room = db.execute("SELECT MIN(id) FROM rooms WHERE project_id=?", (project,)).fetchone()[0]
        else:
            project = db.execute("INSERT INTO projects(name,focus,primary_path,trusted,reference) VALUES(?,?,?,?,?)",
                                 fields).lastrowid
            room = db.execute("INSERT INTO rooms(project_id,name,focus,members) VALUES(?,'프로젝트 대화방','',?)",
                              (project, DEFAULT_MEMBERS)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("같은 이름의 프로젝트가 있습니다.") from None
    return {"id": project, "room": room}


def save_room(db, data, available):
    project = identifier(data.get("project"))
    if not db.execute("SELECT 1 FROM projects WHERE id=?", (project,)).fetchone():
        raise ValueError("프로젝트를 찾을 수 없습니다.")
    name = label(data.get("name"), 80)
    focus = label(data.get("focus", ""), 1500, required=False)
    previous = [FOLDER, CODEX]
    if "id" in data:
        _, old = scope(db, data["id"])
        if old["project_id"] != project:
            raise ValueError("프로젝트에서 대화방을 찾을 수 없습니다.")
        if old["direct"]:
            raise ValueError("개인톡의 참여자는 정해져 있습니다.")
        previous = old["members"]
    members = data.get("members", previous)
    if (not isinstance(members, list) or len(members) > 64
            or any(not isinstance(m, str) or m not in available | set(previous) for m in members)):
        raise ValueError("등록된 참여자를 선택하세요.")
    fields = (name, focus, json.dumps(list(dict.fromkeys(members)), ensure_ascii=False), project)
    try:
        if "id" in data:
            room = identifier(data["id"])
            if not db.execute("UPDATE rooms SET name=?,focus=?,members=? WHERE project_id=? AND id=?",
                              (*fields, room)).rowcount:
                raise ValueError("프로젝트에서 대화방을 찾을 수 없습니다.")
        else:
            room = db.execute("INSERT INTO rooms(name,focus,members,project_id) VALUES(?,?,?,?)", fields).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("이 프로젝트에 같은 이름의 방이 있습니다.") from None
    return {"id": room}
