"""Routes for the coach: the daily plan, the practice memory and the notes after a real interview."""
import re
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, jsonify, redirect, request, url_for

from robin.coach.after_interview import (
    LONGEST_QUESTION, MOST_QUESTIONS, job_post_with_questions, keep_questions, practice_question, questions_from, questions_in_talk)
from robin.coach.daily_plan import daily_plan, interview_day, set_interview_day, spoken_plan
from robin.coach.practice_history import (
    compare_with_earlier, forget_practice, habit_counts, habits_in, practice_rows, reminder, save_answer)
from robin.interview.question_plan import plan_id
from robin.interview.rounds import add_round
from robin.talk.lessons import lessons_for_job
from robin.talk.memory import turns_to_keep
from robin.talk.routes import text_list

LARGEST_REQUEST = 400_000
MOST_DAYS_AHEAD = 365


def rounds_of(conn, job_id):
    return [dict(row) for row in conn.execute(
        "SELECT id, position, kind, title FROM practice_rounds WHERE job=? ORDER BY position", (job_id,))]


def lessons_learned(conn, day):
    return {row[0] for row in conn.execute("SELECT said FROM talk_memory WHERE kind='lesson' AND day=?", (day.isoformat(),))}


def plan_of_job(conn, job, pack, today):
    """(the day of the interview, the plan until then)"""
    interview = interview_day(conn, job["id"])
    post = {"role": job["role"], "details": job["details"], "questions": pack["questions"]}
    # A habit is yours, not the job's. But a round belongs to one job, so rows of other jobs change nothing there.
    rows = practice_rows(conn)
    for row in rows:
        row["stage"] = row["stage"] if row["job"] == job["id"] else None
    return interview, daily_plan(today, interview, rounds_of(conn, job["id"]), rows, lessons_for_job(post), lessons_learned(conn, today))


def valid_answer(row, questions):
    return (isinstance(row, dict) and type(row.get("index")) is int and 0 <= row["index"] < questions
            and isinstance(row.get("answers"), list) and 1 <= len(row["answers"]) <= 4
            and all(isinstance(text, str) and len(text) <= 4000 for text in row["answers"])
            and (row.get("pace") is None or (type(row["pace"]) is int and 0 < row["pace"] < 600)))


def coach_routes(db, open_job, open_room_job, write_plan):
    bp = Blueprint("coach", __name__)

    @bp.before_request
    def enabled():
        if not current_app.config["COACH"]:
            abort(404)
        if request.endpoint in ("coach.practised", "coach.told"):
            request.max_content_length = LARGEST_REQUEST

    def back_to_job(job_id, place):
        return redirect(url_for("job", job_id=job_id, _anchor=place), 303)

    @bp.post("/jobs/<job_id>/interview-day")
    def choose_day(job_id):
        open_job(job_id)
        text = request.form.get("day", "").strip()
        try:
            day = date.fromisoformat(text) if text else None
        except ValueError:
            abort(400, "Choose a date.")
        today = date.today()
        if day and not today <= day <= today + timedelta(days=MOST_DAYS_AHEAD):
            abort(400, "Choose a day from today to one year from now.")
        with db():
            set_interview_day(db(), job_id, day)
        return back_to_job(job_id, "plan")

    @bp.post("/jobs/<job_id>/room/practised")
    def practised(job_id):
        """The report of one practice. Only the details, the day and the speed are kept. The words are not."""
        _, pack = open_room_job(job_id)
        data = request.get_json()
        if not isinstance(data, dict) or data.get("plan") != plan_id(pack):
            abort(409)
        run, answers, stage = data.get("run"), data.get("answers"), pack.get("stage", {})
        if not isinstance(run, str) or not re.fullmatch(r"[0-9a-f]{32}", run) or not isinstance(answers, list) \
                or not all(valid_answer(row, len(pack["questions"])) for row in answers):
            abort(400)
        with db():
            for row in answers:
                shown, missing = habits_in(pack["questions"][row["index"]], stage.get("kind"), row["answers"])
                save_answer(db(), run, row["index"], job_id, stage.get("id", ""), date.today(), shown, missing, row.get("pace"))
        return jsonify(compare_with_earlier(practice_rows(db()), run))

    @bp.post("/practice-history/forget")
    def forget():
        """One practice (from the room) or all of them (from the job page)."""
        data = request.get_json(silent=True) or {}
        run = data.get("run") if isinstance(data, dict) else None
        if run is not None and not (isinstance(run, str) and re.fullmatch(r"[0-9a-f]{32}", run)):
            abort(400)
        with db():
            forget_practice(db(), run)
        if run:
            return "", 204
        job_page = request.form.get("back", "")
        return redirect(job_page if re.fullmatch(r"/jobs/[0-9a-f-]{32,36}", job_page) else url_for("home"), 303)

    @bp.post("/jobs/<job_id>/told")
    def told(job_id):
        """What you told Robin in a talk. "They asked me how I test my code" becomes a question to practise."""
        open_job(job_id)
        data = request.get_json()
        turns = data.get("said") if isinstance(data, dict) else None
        if not text_list(turns, 200, 4000):
            abort(400)
        questions = [question for turn in turns_to_keep(turns) for question in questions_in_talk(turn)]
        with db():
            added = keep_questions(db(), job_id, questions)
        return jsonify(added=added)

    @bp.post("/jobs/<job_id>/next-round")
    def next_round(job_id):
        """A new round from the questions of your real interview, and new questions that go one step further."""
        row, pack = open_job(job_id)
        asked, title = questions_from(request.form.get("asked", "")), request.form.get("title", "").strip()
        if not asked or not 1 <= len(title) <= 80:
            abort(400, "Write the questions they asked, one on each line, and a name for the next round.")
        if len(asked) > MOST_QUESTIONS or any(len(question) > LONGEST_QUESTION for question in asked):
            abort(400, f"Use at most {MOST_QUESTIONS} questions, with at most {LONGEST_QUESTION} letters each.")
        if request.form.get("plan") != plan_id(pack):
            abort(409, "The questions changed. Open the job again.")
        new = []
        if current_app.config["AI_PLANS"]:
            previous = [question["text"] for question in pack["questions"]] + asked
            new = write_plan(row["company"], row["role"], job_post_with_questions(row["details"], asked), False,
                             rounds=[("team", title)], previous=previous)["questions"]
        with db():
            db().execute("BEGIN IMMEDIATE")
            open_job(job_id)
            number = db().execute("SELECT MAX(position)+1 FROM practice_rounds WHERE job=?", (job_id,)).fetchone()[0] or 1
            add_round(db(), job_id, pack["questions"], number, "team", title, [*map(practice_question, asked), *new])
            db().execute("DELETE FROM asked_questions WHERE job=?", (job_id,))
            interview = interview_day(db(), job_id)
            if interview and interview <= date.today():
                set_interview_day(db(), job_id, None)
        return back_to_job(job_id, "rounds")

    def talk_line(job_id):
        """What Robin says about your plan when you call her for this job."""
        if not current_app.config["COACH"]:
            return ""
        job, pack = open_job(job_id)
        interview, plan = plan_of_job(db(), job, pack, date.today())
        return spoken_plan(plan, interview, date.today())

    def start_line():
        return reminder(practice_rows(db())) if current_app.config["COACH"] else ""

    def memory_view():
        """What Robin remembers about all your practice, for the job page."""
        rows = practice_rows(db())
        return {"answers": len(rows), "habits": habit_counts(rows)}

    current = {"talk_line": talk_line, "start_line": start_line, "memory_view": memory_view}
    return bp, current
