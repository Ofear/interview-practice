"""One optional private checkpoint per job on this single-user computer."""
import json
import re
import secrets
import time

from flask import Blueprint, abort, current_app, jsonify, request

from robin.interview.question_plan import plan_id
from robin.interview.rounds import exercise_for
from robin.technical import exercises

WEEK = 7 * 24 * 3600
MAX_BYTES = 2_000_000


def init_checkpoints(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS checkpoints (
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
        revision TEXT NOT NULL, expires INTEGER NOT NULL, state TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS practice_slots (
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE, next_key TEXT NOT NULL)""")
    conn.execute("DELETE FROM checkpoints WHERE expires<=?", (int(time.time()),))


def short_text(value, limit=4000):
    return isinstance(value, str) and len(value) <= limit


def valid_run(value):
    """The number of one practice in Robin's memory. Older saves have none."""
    return isinstance(value, str) and bool(re.fullmatch(r"(?:[0-9a-f]{32})?", value))


def valid_steps(value):
    """The questions Robin asked while you worked, with your answers."""
    return isinstance(value, list) and len(value) <= 12 and all(
        isinstance(row, dict) and short_text(row.get("question"), 400) and short_text(row.get("reply"), 2000) for row in value)


def valid_asked(value):
    return isinstance(value, list) and len(value) <= 12 and all(short_text(text, 400) for text in value)


def valid_delivery(value, count):
    """How you spoke and where you looked, for each question. Only numbers."""
    return isinstance(value, list) and len(value) <= count and all(
        row is None or (isinstance(row, dict) and len(row) <= 12 and all(
            type(number) in (int, float) and 0 <= number <= 86400 for number in row.values())) for row in value)


def hint_total(pack):
    task = exercises.task_for(pack) if pack.get("stage", {}).get("kind") == "coding" else None
    return len(task["hints"]) if task else 0


def valid_hints(value, total):
    """[hints used, hints in the task] from the coding panel. Other rounds have no hints."""
    return (isinstance(value, list) and len(value) == 2 and all(type(n) is int for n in value)
            and 0 <= value[0] <= value[1] == total)


def valid_comparison(value):
    if not isinstance(value, dict) or not short_text(value.get("summary"), 400):
        return False
    for group, detail in (("better", "quote"), ("work", "previous")):
        rows = value.get(group)
        if not isinstance(rows, list) or len(rows) > 8:
            return False
        if not all(isinstance(row, dict) and short_text(row.get("label"), 400)
                   and short_text(row.get(detail)) for row in rows):
            return False
    return True


def valid_snapshot(state, count):
    if any(key in state and type(state[key]) is not bool for key in ("handsFree", "longPauses", "remembers")):
        return False
    if state.get("style","mock") not in ("mock","coach") or not short_text(state.get("companyNotes",""),2000):
        return False
    if not valid_run(state.get("run", "")) or not valid_delivery(state.get("delivery", []), count):
        return False
    parts = state.get("answerParts", [])
    if not isinstance(parts, list) or not all(short_text(part) for part in parts):
        return False
    if not short_text(state.get("pendingWords", "")) or type(state.get("spokenDraft", False)) is not bool:
        return False
    exchanges = state.get("exchanges", [])
    if not isinstance(exchanges, list) or not all(
            isinstance(row, dict) and type(row.get("index")) is int and 0 <= row["index"] < count
            and row.get("phase") in ("hello", "main", "follow") and row.get("kind") in ("explain", "probe", "advance", "extra")
            and short_text(row.get("prompt", ""), 1200) and short_text(row.get("you")) and short_text(row.get("robin"), 1200) and short_text(row.get("origin"), 100)
            for row in exchanges):
        return False
    starts = state.get("phaseStarts", [])
    if not isinstance(starts, list) or len(starts) > count + 1 or not all(
            start is None or (type(start) is int and 0 <= start <= 86400000) for start in starts):
        return False
    entries = state.get("entries")
    baseline = state.get("baseline")
    if not isinstance(baseline, list) or len(baseline) > count or not all(short_text(v) for v in baseline):
        return False
    if not short_text(state.get("background"), 2000) or not short_text(state.get("termsText"), 300) \
            or not short_text(state.get("ownWordsText", ""), 300):
        return False
    if not isinstance(entries, list) or len(entries) > count:
        return False
    index, phase = state["index"], state["phase"]
    if phase == "hello" and (entries or index):
        return False
    if phase == "main" and (index >= count or index != len(entries)):
        return False
    if phase == "follow" and index + 1 != len(entries):
        return False
    for number, entry in enumerate(entries):
        if isinstance(entry, dict) and entry.get("skipped") is True:
            entry.clear()
            entry["skipped"] = True
            continue
        if not isinstance(entry, dict) or not all(short_text(entry.get(k)) for k in
                ("answer", "tip", "follow", "followOrigin")):
            return False
        if not all(short_text(entry.get(k, "")) for k in ("quote", "reply", "closingTip")):
            return False
        extra = entry.get("extra", {})
        if not isinstance(extra, dict) or not all(short_text(extra.get(k, "")) for k in ("prompt", "answer", "origin")):
            return False
        if "note" in entry:
            note = entry["note"]
            if not isinstance(note, dict) or not short_text(note.get("source", ""), 100) or not short_text(note.get("note"), 620) or not short_text(note.get("quote"), 320):
                return False
            quotes = [entry["answer"], entry.get("reply", ""), extra.get("answer", "")]
            work = state.get("work")
            if isinstance(work, dict) and work.get("index") == number:
                quotes.extend([work.get("value", ""), work.get("reply", "")])
            if not any(isinstance(text, str) and note["quote"] in text for text in quotes):
                return False
        retries = entry.get("retries")
        if not isinstance(retries, list) or not all(isinstance(r, dict) and short_text(r.get("answer"))
                and ("comparison" not in r or valid_comparison(r["comparison"])) for r in retries):
            return False
        if "comparison" in entry and not valid_comparison(entry["comparison"]):
            return False
        if "at" in entry and (type(entry["at"]) is not int or not 0<=entry["at"]<=86400000):
            return False
        strengths=entry.get("strengths",[])
        if not isinstance(strengths,list) or len(strengths)>8 or not all(isinstance(item,dict)
                and short_text(item.get("label"),400) and short_text(item.get("quote"),4000)
                and item["quote"] in entry["answer"] for item in strengths):
            return False
        for key,fields in (("priorTurn",("answer","follow","reply")),("transfer",("question","answer"))):
            if key in entry and (not isinstance(entry[key],dict) or not all(short_text(entry[key].get(f)) for f in fields)):
                return False
        transfer = entry.get("transfer", {})
        if "comparison" in transfer and not valid_comparison(transfer["comparison"]):
            return False
        entry.pop("question", None)  # Restore the question and its links from the saved job.
    return True


def checkpoint_routes(db, open_job):
    bp = Blueprint("checkpoints", __name__)

    @bp.route("/jobs/<job_id>/room/save", methods=["GET", "POST"])
    def checkpoint(job_id):
        if not current_app.config["ROOM_ENABLED"] or not current_app.config["TIMED_ENABLED"]:
            abort(404)
        conn = db()
        conn.execute("BEGIN IMMEDIATE")
        job, pack = open_job(job_id)
        stage = pack.get("stage")
        key = stage["id"] if stage else job_id
        store, slots = ("round_checkpoints", "round_slots") if stage else ("checkpoints", "practice_slots")
        with conn:
            conn.execute(f"DELETE FROM {store} WHERE expires<=?", (int(time.time()),))
            if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
                abort(404)
            row = conn.execute(f"SELECT revision,state FROM {store} WHERE job=?", (key,)).fetchone()
            def empty_room():
                conn.execute(f"INSERT OR IGNORE INTO {slots} VALUES(?, ?)", (key, secrets.token_hex(16)))
                create_key = conn.execute(f"SELECT next_key FROM {slots} WHERE job=?", (key,)).fetchone()[0]
                return jsonify(revision=None), 200, {"X-Create-Key": create_key}

            if request.method == "GET":
                return jsonify(revision=row["revision"], state=json.loads(row["state"])) if row else empty_room()
            data = request.get_json()
            if not isinstance(data, dict):
                abort(400)
            current = row["revision"] if row else None
            if data.get("action") == "delete":
                if current and data.get("revision") != current:
                    abort(409)
                conn.execute(f"DELETE FROM {store} WHERE job=?", (key,))
                conn.execute(f"DELETE FROM {slots} WHERE job=?", (key,))
                return empty_room()
            rev = data.get("writeId")
            if not isinstance(rev, str) or not re.fullmatch(r"[a-f0-9]{32}", rev):
                abort(400)
            duplicate = rev == current
            if not duplicate and (data.get("revision") != current or data.get("action") != ("update" if row else "create")):
                abort(409)
            if not row:
                slot = conn.execute(f"SELECT next_key FROM {slots} WHERE job=?", (key,)).fetchone()
                if not slot or data.get("createKey") != slot[0]:
                    abort(409)
                # Consume the creation key so a delayed create cannot restore a deleted room.
                conn.execute(f"DELETE FROM {slots} WHERE job=?", (key,))
            state = data.get("state")
            if not isinstance(state, dict) or state.get("plan") != plan_id(pack):
                abort(409)
            if state.get("phase") not in ("hello", "main", "follow", "report"):
                abort(400)
            if type(state.get("minutes")) is not int or state["minutes"] not in (0, 30, 45, 60):
                abort(400)
            if type(state.get("elapsed")) is not int or not 0 <= state["elapsed"] <= 86400000:
                abort(400)
            if type(state.get("index")) is not int or not 0 <= state["index"] <= len(pack["questions"]):
                abort(400)
            work=state.get("work")
            if work is not None and (not isinstance(work,dict) or not stage or stage["kind"] not in ("work","coding","design")
                    or type(work.get("index")) is not int or not 0<=work["index"]<len(pack["questions"])
                    or work.get("prompt")!=exercise_for(pack) or work.get("origin") not in ("Robin","Round plan")
                    or not short_text(work.get("value"),8000) or not short_text(work.get("draft",""),8000) or not short_text(work.get("follow",""),250)
                    or not short_text(work.get("reply",""),2000)
                    or work.get("language","python") not in ("python","javascript")
                    or work.get("draftLanguage","python") not in ("python","javascript")
                    or not short_text(work.get("check",""),600)
                    or not valid_hints(work.get("hints",[0,hint_total(pack)]), hint_total(pack))
                    or not valid_steps(work.get("steps",[])) or not valid_asked(work.get("asked",[]))
                    or not isinstance(work.get("earlierReplies",[]),list)
                    or not all(isinstance(row,dict) and short_text(row.get("question"),250)
                               and short_text(row.get("reply"),2000) for row in work.get("earlierReplies",[]))):
                abort(400)
            if not valid_snapshot(state, len(pack["questions"])):
                abort(400)
            if duplicate:
                if json.loads(row["state"]) != state:
                    abort(409)
                return jsonify(revision=rev)
            conn.execute(f"INSERT OR REPLACE INTO {store}(job,revision,expires,state) VALUES(?,?,?,?)",
                         (key, rev, int(time.time()) + WEEK, json.dumps(state)))
        return jsonify(revision=rev)

    return bp
