"""Routes for "Talk to Robin": free talk and short lessons, with what she remembers from earlier calls."""
import json
import logging
import os
import queue
import re
import socket
import threading
from datetime import date, datetime

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, request

from robin.coach.after_interview import has_room
from robin.language_model import LocalCoach, spoken_file
from robin.models import model_dir
from robin.speech.job_words import terms_for
from robin.talk.conversation import MODEL_ERRORS, ask_model, opening_turn, quiet_turn, talk_messages, talk_turn
from robin.talk.lessons import LESSONS, lesson_by_id
from robin.talk.memory import MOST_IN_ONE_PROMPT, lines_to_choose_from, next_to_ask, pick_lines, remember, saved_memory, turns_to_keep

TALK_MODEL = "spoken-bolt-e2b.gguf"
LARGEST_REQUEST = 300_000


class TalkCoach(LocalCoach):
    """The model for free talk. It runs on the processor, so the graphics card keeps room for the voice and the face."""
    on_gpu, threads, cache_mib, idle_seconds = False, 8, 512, 900
    preparing = None

    def stop_preparing(self):
        """The person went on speaking, so the reply that was being prepared is old. Free the model for the new one."""
        open_socket = getattr(self.connection, "sock", None)
        if self.preparing and open_socket:
            try:
                open_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def turn_lines(make_turn):
    """One JSON line with the first sentence as soon as it is ready, then one line with the whole turn."""
    lines = queue.Queue()

    def work():
        try:
            lines.put({"turn": make_turn(lambda first: lines.put({"first": first}))})
        except Exception as error:
            logging.getLogger(__name__).warning("Robin's reply failed (%s)", type(error).__name__)
            lines.put({"turn": None})

    threading.Thread(target=work, name="talk-reply", daemon=True).start()
    while True:
        line = lines.get()
        yield json.dumps(line) + "\n"
        if "turn" in line:
            return


def talk_file():
    chosen = os.getenv("INTERVIEW_TALK_FILE", TALK_MODEL)
    return chosen if (model_dir() / chosen).is_file() else spoken_file()


def plain_text(value):
    """A broken letter pair cannot be saved."""
    return isinstance(value, str) and not re.search("[\ud800-\udfff]", value)


def row_number(value):
    return type(value) is int and 0 < value < 2 ** 63


def text_list(value, most, longest):
    return isinstance(value, list) and len(value) <= most and all(plain_text(item) and len(item) <= longest for item in value)


def valid_history(value):
    return isinstance(value, list) and len(value) <= 20 and all(
        isinstance(row, dict) and all(isinstance(row.get(key), str) and len(row[key]) <= 1200 for key in ("you", "robin"))
        for row in value)


def valid_lesson(value):
    if value is None:
        return True
    lesson = lesson_by_id(value.get("id")) if isinstance(value, dict) and isinstance(value.get("id"), str) else None
    return bool(lesson) and type(value.get("step")) is int and 0 <= value["step"] < len(lesson["steps"])


def talk_routes(db, open_job, box_words, plan_line=lambda _job: ""):
    bp = Blueprint("talk", __name__)
    model = TalkCoach(talk_file())

    @bp.before_request
    def enabled():
        if not current_app.config["ROOM_ENABLED"] or not current_app.config["TALK"]:
            abort(404)
        # A long talk sends more text than the other pages do.
        request.max_content_length = LARGEST_REQUEST

    def job_for(job_id):
        if not job_id:
            return None
        if not isinstance(job_id, str):
            abort(400)
        row, pack = open_job(job_id)
        return {"id": row["id"], "role": row["role"], "company": row["company"], "details": row["details"], "questions": pack["questions"]}

    def request_data():
        data = request.get_json()
        if not isinstance(data, dict) or type(data.get("remember", False)) is not bool:
            abort(400)
        return data, job_for(data.get("job"))

    def memory_for(data):
        return saved_memory(db(), date.today()) if data.get("remember") else []

    @bp.get("/talk")
    def page():
        job = job_for(request.args.get("job"))
        words = []
        if job:
            row, pack = open_job(job["id"])
            words = box_words([*pack.get("own_words", []), *terms_for(row)])
        jobs = db().execute("SELECT id, company, role FROM jobs ORDER BY rowid DESC").fetchall()
        return render_template("talk.html", job=job, jobs=jobs, terms=words, lessons=LESSONS,
                               memory=list(reversed(saved_memory(db(), date.today()))))

    @bp.post("/talk/warm")
    def warm():
        """Load the model and let it read its instructions, so the first reply is fast."""
        data, job = request_data()
        try:
            ask_model(model, talk_messages("Hi.", [], memory_for(data)[-MOST_IN_ONE_PROMPT:], job), spoken=False, max_tokens=1)
        except MODEL_ERRORS:
            current_app.logger.warning("The talk model is not ready")
        return "", 204

    @bp.post("/talk/opening")
    def opening():
        data, job = request_data()
        memory = memory_for(data)
        plan = plan_line(job["id"]) if job else ""
        ask_about = None if plan else next_to_ask(memory)
        turn = opening_turn(model, datetime.now(), memory=memory, ask_about=ask_about, job=job, plan=plan)
        return jsonify({**turn, "askedAbout": ask_about["id"] if ask_about else None})

    @bp.post("/talk/asked")
    def asked():
        """Robin said her opening question aloud, so she does not ask it again in the next call."""
        data = request.get_json()
        if not isinstance(data, dict) or not row_number(data.get("id")):
            abort(400)
        with db():
            db().execute("UPDATE talk_memory SET asked=1 WHERE id=?", (data["id"],))
        return "", 204

    def checked_talk(data):
        if not valid_history(data.get("history", [])) or not text_list(data.get("earlier", []), 80, 300) or not valid_lesson(data.get("lesson")):
            abort(400)

    @bp.post("/talk/reply")
    def answer():
        data, job = request_data()
        words = data.get("text")
        checked_talk(data)
        if not isinstance(words, str) or not 1 <= len(words.strip()) <= 4000 or any(
                type(data.get(key, False)) is not bool for key in ("spoken", "preview")):
            abort(400)
        memory = memory_for(data)
        older = [row["said"] for row in memory[:-MOST_IN_ONE_PROMPT]]
        model.stop_preparing()
        this_turn = object()
        model.preparing = this_turn if data.get("preview") else None

        # The same rules as when the call ends, so Robin never says that she keeps a line that she will drop.
        keeps_questions = bool(job and data.get("remember") and current_app.config["COACH"] and has_room(db(), job["id"])
                               and turns_to_keep([words]))

        def make_turn(on_first=None):
            turn = talk_turn(model, words, datetime.now(), history=data.get("history", []), earlier=[*older, *data.get("earlier", [])],
                             memory=memory[-MOST_IN_ONE_PROMPT:], job=job, lesson=data.get("lesson"), spoken=data.get("spoken", False),
                             on_first=on_first, keeps_questions=keeps_questions)
            if model.preparing is this_turn:
                model.preparing = None
            return turn

        if data.get("early") is True:
            return Response(turn_lines(make_turn), mimetype="application/x-ndjson")
        return jsonify(make_turn())

    @bp.post("/talk/quiet")
    def quiet():
        data, job = request_data()
        checked_talk(data)
        return jsonify(quiet_turn(model, history=data.get("history", []), job=job, lesson=data.get("lesson")))

    @bp.post("/talk/remember")
    def keep():
        data = request.get_json()
        if not isinstance(data, dict) or not text_list(data.get("said"), 200, 4000) or not text_list(data.get("lessons", []), 40, 40):
            abort(400)
        lessons = [lesson_by_id(name)["title"] for name in data.get("lessons", []) if lesson_by_id(name)]
        chosen = pick_lines(model, lines_to_choose_from(data["said"]))
        with db():
            added = remember(db(), date.today(), chosen, lessons)
        return jsonify(added=added, memory=[{"id": row["id"], "kind": row["kind"], "said": row["said"], "when": row["when"]}
                               for row in reversed(saved_memory(db(), date.today()))])

    @bp.post("/talk/forget")
    def forget():
        data = request.get_json()
        if not isinstance(data, dict) or (data.get("all") is not True and not row_number(data.get("id"))):
            abort(400)
        with db():
            if data.get("all") is True:
                db().execute("DELETE FROM talk_memory")
            else:
                db().execute("DELETE FROM talk_memory WHERE id=?", (data["id"],))
        return "", 204

    return bp, model
