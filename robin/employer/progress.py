"""Applicant-only progress and independent invites for successive hiring rounds."""

import json
import secrets

from flask import abort

STAGES = ("First conversation", "Work sample", "Team interview", "Final interview")
SCHEMA = """
CREATE TABLE IF NOT EXISTS round_settings(
    round_id TEXT PRIMARY KEY REFERENCES rounds(id) ON DELETE CASCADE, stage TEXT NOT NULL, minutes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS interview_series(
    interview TEXT PRIMARY KEY REFERENCES interviews(id) ON DELETE CASCADE, series TEXT NOT NULL,
    position INTEGER NOT NULL, UNIQUE(series,position));
CREATE TABLE IF NOT EXISTS interview_progress(
    interview TEXT PRIMARY KEY REFERENCES interviews(id) ON DELETE CASCADE, version INTEGER NOT NULL,
    last_write TEXT NOT NULL, content TEXT NOT NULL);
"""


def issue(db, round_id, expires, series=None, position=1):
    seat = secrets.token_hex(16)
    db.execute("INSERT INTO interviews(id,round_id,expires) VALUES(?,?,?)", (seat, round_id, expires))
    db.execute("INSERT INTO interview_series VALUES(?,?,?)", (seat, series or seat, position))
    return seat


def load_progress(db, key):
    saved = db.execute("SELECT * FROM interview_progress WHERE interview=?", (key,)).fetchone()
    if not saved:
        return {"version": 0, "index": 0, "elapsed": 0, "responses": {}, "paused": False}
    return {**json.loads(saved["content"]), "version": saved["version"]}


def update_progress(db, row, payload):
    if not isinstance(payload, dict):
        abort(400)
    plan = json.loads(row["plan"])
    index, elapsed, words = (payload.get(k) for k in ("index", "elapsed", "responses"))
    if (
        type(index) is not int
        or not 0 <= index < len(plan)
        or type(elapsed) is not int
        or not 0 <= elapsed <= 86400
        or type(payload.get("paused")) is not bool
        or not isinstance(words, dict)
        or len(words) > len(plan)
    ):
        abort(400)
    for number, fields in words.items():
        if number not in {str(i) for i in range(len(plan))} or not isinstance(fields, dict):
            abort(400)
        question = plan[int(number)]
        for name, limit in (("answer", 4000), ("follow", 4000), ("work", 8000), ("draft", 8000)):
            value = fields.get(name, "")
            if (
                not isinstance(value, str)
                or len(value) > limit
                or (name != "answer" and value and not question.get("work" if name == "draft" else name))
            ):
                abort(400)
        if (
            fields.keys() - {"answer", "follow", "work", "draft", "at"}
            or type(fields.get("at", 0)) is not int
            or not 0 <= fields.get("at", 0) <= 86400
        ):
            abort(400)
    state = dict(index=index, elapsed=elapsed, responses=words, paused=payload["paused"])
    for key in ("handsFree", "longPauses"):
        if key in payload:
            if type(payload[key]) is not bool:
                abort(400)
            state[key] = payload[key]
    data = json.dumps(state, sort_keys=True)
    op, version = payload.get("write"), payload.get("version")
    if not isinstance(op, str) or len(op) != 36 or type(version) is not int:
        abort(400)
    saved = db.execute("SELECT * FROM interview_progress WHERE interview=?", (row["id"],)).fetchone()
    if saved and saved["last_write"] == op and saved["content"] == data:
        return saved["version"]
    if version != (saved["version"] if saved else 0):
        abort(409, "This room changed in another tab. Reopen it to see the saved answers.")
    db.execute(
        "INSERT OR REPLACE INTO interview_progress VALUES(?,?,?,?)", (row["id"], version + 1, op, data)
    )
    return version + 1
