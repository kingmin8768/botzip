"""Room-local relationship evidence for Botzip.

Call ingest after storing the body or successful reply, in the same transaction.
A standalone line with exactly two literal arrows declares one directed fact:

    검색봇 → 사용 → SQLite

Each field is 1–160 printable characters after trimming. Fenced code, quoted
lines, and indented code are skipped. Other prose can be captured manually.
Install after the turns.room_id migration. Transaction ownership stays with
the caller, including during installation and retries.
"""

import re
import sqlite3
import unicodedata


FIELDS = ("subject", "relation", "object")
COLUMNS = ("id", "turn", "source", *FIELDS)
EVIDENCE_LIMIT = 8


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS facts (
        id INTEGER PRIMARY KEY,
        turn INTEGER NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
        source TEXT NOT NULL CHECK(source IN ('body', 'reply')),
        subject TEXT NOT NULL, relation TEXT NOT NULL, object TEXT NOT NULL,
        UNIQUE(turn, source, subject, relation, object)
    )""")


def _id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("올바른 번호가 필요합니다.")
    return value


def _field(value):
    if isinstance(value, str):
        value = value.strip()
        if 1 <= len(value) <= 160 and value.isprintable() and "→" not in value:
            return value
    raise ValueError("주체, 관계, 대상은 화살표 없이 각각 1~160자로 입력하세요.")


def _source_text(db, room_id, turn, source):
    if source not in ("body", "reply"):
        raise ValueError("출처를 확인하세요.")
    row = db.execute("SELECT body, status, reply FROM turns WHERE room_id=? AND id=?",
                     (_id(room_id), _id(turn))).fetchone()
    if row:
        text = row[0] if source == "body" else row[2]
        if source == "reply" and row[1] != "done":
            text = None
        if isinstance(text, str) and text.strip():
            return text
    raise ValueError("이 방에서 출처로 쓸 수 있는 메시지를 찾을 수 없습니다.")


def facts(db, room_id):
    rows = db.execute("""SELECT f.id, f.turn, f.source, f.subject, f.relation, f.object
                         FROM turns t JOIN facts f ON f.turn=t.id
                         WHERE t.room_id=? ORDER BY f.id""", (_id(room_id),))
    return [dict(zip(COLUMNS, row)) for row in rows]


def _insert(db, values):
    cursor = db.execute("""INSERT INTO facts(turn, source, subject, relation, object)
                           VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", values)
    if cursor.rowcount:
        return cursor.lastrowid
    return db.execute("""SELECT id FROM facts WHERE turn=? AND source=?
                         AND subject=? AND relation=? AND object=?""", values).fetchone()[0]


def save(db, room_id, data):
    """Save an editable triple with a fixed source. Identical saves are idempotent."""
    if not isinstance(data, dict) or _id(data.get("room", room_id)) != room_id:
        raise ValueError("방과 관계 데이터를 확인하세요.")
    turn, source = data.get("turn"), data.get("source")
    _source_text(db, room_id, turn, source)
    triple = tuple(_field(data.get(key)) for key in FIELDS)
    if "id" not in data:
        return _insert(db, (turn, source, *triple))

    fact_id = _id(data["id"])
    try:
        cursor = db.execute("""UPDATE facts SET subject=?, relation=?, object=?
                               WHERE id=? AND turn=? AND source=?""", (*triple, fact_id, turn, source))
    except sqlite3.IntegrityError:
        raise ValueError("같은 출처에 이미 저장한 관계입니다.") from None
    if not cursor.rowcount:
        raise ValueError("이 출처에 연결된 관계를 찾을 수 없습니다.")
    return fact_id


def ingest(db, room_id, turn_id, source, text):
    """Capture declarations in source order. Malformed lines remain ordinary text."""
    if text != _source_text(db, room_id, turn_id, source):
        raise ValueError("메시지 원문이 출처와 다릅니다.")
    captured = []
    fence = ""
    for line in text.splitlines():
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = ""
            continue
        marker = re.match(r"^`{3,}|^~{3,}", stripped)
        if marker:
            fence = marker[0]
            continue
        if line.startswith(("    ", "\t")) or stripped.startswith(">") or stripped.count("→") != 2:
            continue
        try:
            triple = tuple(_field(part) for part in stripped.split("→"))
        except ValueError:
            continue
        captured.append(_insert(db, (turn_id, source, *triple)))
    return captured


def _normal(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def retrieve(db, room_id, question, selected=None):
    """Return at most eight facts: explicit pins, entity matches, then one hop.

    The pin can be a fact ID or a fact object. Only its ID is trusted.
    A missing or out-of-room pin is an invalid request.
    """
    if not isinstance(question, str):
        raise ValueError("질문은 텍스트로 입력하세요.")
    rows = facts(db, room_id)
    by_id = {row["id"]: row for row in rows}
    result = {}
    if selected is not None:
        fact_id = _id(selected.get("id") if isinstance(selected, dict) else selected)
        if fact_id not in by_id:
            raise ValueError("이 방에서 선택한 관계를 찾을 수 없습니다.")
        result[fact_id] = by_id[fact_id]

    endpoints = {row["id"]: {_normal(row["subject"]), _normal(row["object"])} for row in rows}
    entities = {name for pair in endpoints.values() for name in pair}
    query = _normal(question)
    # Match whole names, including names followed by a Korean case particle.
    suffix = r"(?:에서는|에서|에는|에게|으로|은|는|이|가|을|를|의|와|과|도|로|에)?(?!\w)"
    matched = {name for name in entities if name in query and
               re.search(r"(?<!\w)" + re.escape(name) + suffix, query)}
    direct = [i for i in endpoints if endpoints[i] & matched]
    direct.sort(key=lambda i: (len(endpoints[i] & matched), i), reverse=True)
    for i in direct:
        if len(result) == EVIDENCE_LIMIT:
            break
        result[i] = by_id[i]
    frontier = {name for i in result for name in endpoints[i]}
    for i in reversed(endpoints):
        if len(result) == EVIDENCE_LIMIT:
            break
        if endpoints[i] & frontier:
            result[i] = by_id[i]
    return list(result.values())
