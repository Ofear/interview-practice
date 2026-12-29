import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

from flask import Flask, abort, g, redirect, render_template, request, session, url_for

from robin.coach.after_interview import init_asked_questions, kept_questions, move_questions
from robin.coach.daily_plan import init_interview_days, interview_day, set_interview_day
from robin.coach.practice_history import HABITS, init_practice_history
from robin.coach.routes import coach_routes, plan_of_job
from robin.figures import figure_routes
from robin.interview import group, plan_steps
from robin.interview.checkpoints import MAX_BYTES, checkpoint_routes, init_checkpoints
from robin.interview.look import LARGEST_PICTURE
from robin.interview.question_plan import PLAN_VERSION, PlanError, plan_id
from robin.interview.room import PCM_LIMIT, box_words, room_routes
from robin.interview.rounds import KINDS, add_round, ensure_rounds, has_saved_answers, init_rounds, replace_rounds
from robin.jobs.job_link import LinkError, read_job_link
from robin.jobs.research import build_pack
from robin.speech.job_words import clean_words
from robin.speech.voice_match import voice_routes
from robin.talk.memory import init_talk_memory
from robin.talk.routes import talk_routes
from robin.technical import exercises


def create_app(database=None, web_enabled=None):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["localhost", "127.0.0.1"],
                      MAX_CONTENT_LENGTH=48_000, SESSION_COOKIE_SAMESITE="Strict",
                      WORK_SAMPLES=os.getenv("INTERVIEW_WORK_SAMPLES", "1") != "0",
                      HANDS_FREE=os.getenv("INTERVIEW_HANDS_FREE", "1") != "0",
                      OPEN_MIC=os.getenv("INTERVIEW_OPEN_MIC", "1") != "0",
                      YOUR_VOICE=os.getenv("INTERVIEW_YOUR_VOICE", "1") != "0",
                      HUMAN_AVATAR=os.getenv("INTERVIEW_HUMAN_AVATAR", "1") != "0",
                      COACH=os.getenv("INTERVIEW_COACH", "1") != "0",
                      GROUP=os.getenv("INTERVIEW_GROUP", "1") != "0",
                      SHARED_WORK=os.getenv("INTERVIEW_SHARED_WORK", "1") != "0",
                      HOW_YOU_SPEAK=os.getenv("INTERVIEW_HOW_YOU_SPEAK", "1") != "0",
                      LOOK=os.getenv("INTERVIEW_LOOK", "1") != "0",
                      TECHNICAL_ROUNDS=os.getenv("INTERVIEW_TECHNICAL_ROUNDS", "1") != "0",
                      FULL_PHASES=os.getenv("INTERVIEW_FULL_PHASES", "1") != "0",
                      SPOKEN_MODEL=os.getenv("INTERVIEW_SPOKEN_MODEL", "1") == "1",
                      DIALOGUE=os.getenv("INTERVIEW_DIALOGUE", "1") != "0",
                      FAST_TURNS=os.getenv("INTERVIEW_FAST_TURNS", "1") != "0",
                      NATURAL_MOTION=os.getenv("INTERVIEW_NATURAL_MOTION", "1") != "0",
                      FACE=os.getenv("INTERVIEW_FACE", "flashhead"),
                      PROGRESS=os.getenv("INTERVIEW_PROGRESS", "1") != "0",
                      JOB_LINK=os.getenv("INTERVIEW_JOB_LINK", "1") != "0",
                      TALK=os.getenv("INTERVIEW_TALK", "1") != "0",
                      FIRST_WORD_LIPS=os.getenv("INTERVIEW_FIRST_WORD_LIPS", "1") != "0",
                      SPEAKING_AVATAR=os.getenv("INTERVIEW_SPEAKING_AVATAR", "1") != "0",
                      CALL_TOOLS=os.getenv("INTERVIEW_CALL_TOOLS", "1") != "0",
                      ROOM_ENABLED=os.getenv("INTERVIEW_ROOM", "1") != "0",
                      JOB_WORDS_ENABLED=os.getenv("INTERVIEW_JOB_WORDS", "1") != "0",
                      ANSWER_READER=os.getenv("INTERVIEW_ANSWER_READER", "1") != "0",
                      TURN_END=os.getenv("INTERVIEW_TURN_END", "1") != "0",
                      PACED_INTERVIEW=os.getenv("INTERVIEW_PACING", "1") != "0",
                      TIMED_ENABLED=os.getenv("INTERVIEW_TIMED_ROOM", "1") != "0",
                      AI_PLANS=os.getenv("INTERVIEW_AI_PLANS", "1") != "0",
                      WEB_ENABLED=os.getenv("INTERVIEW_WEB_SEARCH", "1") != "0" if web_enabled is None else web_enabled)
    if database is None:
        directory = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-interview"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        database = directory / "jobs.sqlite3"
    with closing(sqlite3.connect(database)) as conn:
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, company TEXT NOT NULL, role TEXT NOT NULL,
            details TEXT NOT NULL, pack TEXT NOT NULL)""")
        conn.execute("CREATE TABLE IF NOT EXISTS local_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT OR IGNORE INTO local_settings VALUES ('session_key', ?)", (secrets.token_hex(32),))
        app.secret_key = conn.execute("SELECT value FROM local_settings WHERE name='session_key'").fetchone()[0]
        init_checkpoints(conn)
        init_rounds(conn)
        init_talk_memory(conn)
        init_practice_history(conn)
        init_interview_days(conn)
        init_asked_questions(conn)
        conn.execute("DELETE FROM round_checkpoints WHERE expires<=?", (int(time.time()),))
        conn.commit()

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(database)
            g.db.execute("PRAGMA foreign_keys=ON")
            g.db.execute("PRAGMA secure_delete=ON")
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close_db(_error):
        if "db" in g:
            g.db.close()

    @app.before_request
    def check_request():
        if request.method == "POST":
            if request.endpoint == "checkpoints.checkpoint":
                request.max_content_length = MAX_BYTES
            if request.endpoint in ("room.hear", "room.live", "room.turn_complete", "voice.numbers"):
                request.max_content_length = PCM_LIMIT
            if request.endpoint == "room.look":
                request.max_content_length = LARGEST_PICTURE
            if request.headers.get("Origin") and request.headers["Origin"] != request.host_url.rstrip("/"):
                abort(403)
            expected = session.get("token")
            token = request.headers.get("X-Room-Token") or request.form.get("token", "")
            if not expected or not secrets.compare_digest(token.encode(), expected.encode()):
                abort(403)
        session.setdefault("token", secrets.token_urlsafe(24))

    @app.after_request
    def local_headers(response):
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff", "Content-Security-Policy":
            "default-src 'self'; media-src 'self' blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"})
        return response

    def open_job(job_id):
        row = db().execute("SELECT * FROM jobs WHERE id = ?", (str(job_id),)).fetchone()
        if not row:
            abort(404)
        return row, json.loads(row["pack"])

    def without_own_words(pack):
        """Saving the job's own words while new questions are written does not change the questions."""
        return {key: value for key, value in pack.items() if key != "own_words"}

    def write_plan(company, role, details, online, **options):
        if not app.config["AI_PLANS"]:
            abort(503, "Writing new questions is off. Saved interviews are still available.")
        key = request.form.get("progress", "")
        if not app.config["PROGRESS"] or not re.fullmatch(r"[0-9a-f]{32}", key):
            key = None
        try:
            with plan_steps.tracking(key):
                return build_pack(company, role, details, online, **options)
        except PlanError as error:
            abort(503, str(error))

    @app.get("/progress/<key>")
    def plan_progress(key):
        status = plan_steps.snapshot(key) if app.config["PROGRESS"] else None
        if status is None:
            abort(404)
        return status

    @app.errorhandler(503)
    def plan_unavailable(error):
        return render_template("plan_error.html", message=error.description), 503

    @app.get("/")
    def home():
        jobs = db().execute("SELECT id, company, role FROM jobs ORDER BY rowid DESC").fetchall()
        coming = [] if not app.config["COACH"] else db().execute(
            "SELECT j.* FROM jobs j JOIN interview_days d ON d.job=j.id WHERE d.day>=? ORDER BY d.day", (date.today().isoformat(),)).fetchall()
        plans = [{"job": row, "interview": interview, "today": plan[0]} for row in coming
                 for interview, plan in [plan_of_job(db(), row, json.loads(row["pack"]), date.today())] if plan]
        return render_template("home.html", plans=plans, jobs=jobs, entry=uuid4().hex, enabled=app.config["WEB_ENABLED"])

    @app.post("/job-link")
    def job_link():
        if not app.config["JOB_LINK"] or not app.config["WEB_ENABLED"]:
            abort(404)
        try:
            return read_job_link(request.form.get("link", "")[:2000])
        except LinkError as error:
            return {"error": str(error)}, 422

    @app.post("/jobs")
    def add_job():
        company, role, details = [request.form.get(key, "").strip() for key in ("company", "role", "details")]
        if not company or not role or len(company) > 100 or len(role) > 100 or len(details) > 8000:
            abort(400, "Enter a company and role. Keep the job notes under 8,000 characters.")
        try:
            job_id = UUID(request.form.get("entry", "")).hex
        except ValueError:
            abort(400)
        existing = db().execute("SELECT company,role,details FROM jobs WHERE id=?", (job_id,)).fetchone()
        if existing and tuple(existing) != (company, role, details):
            abort(409, "This form already saved a different job. Open Add a job to start again.")
        if not existing:
            online = app.config["WEB_ENABLED"] and request.form.get("online") == "on"
            pack = write_plan(company, role, details, online)
            with db():
                added = db().execute("INSERT OR IGNORE INTO jobs VALUES (?, ?, ?, ?, ?)",
                                     (job_id, company, role, details, json.dumps(pack))).rowcount
                if added and app.config["TECHNICAL_ROUNDS"] and app.config["WORK_SAMPLES"]:
                    ensure_rounds(db(), job_id, pack["questions"])
                    exercises.add_default_rounds(db(), job_id, role, pack["questions"], app.config["FULL_PHASES"])
            saved, _ = open_job(job_id)
            if (saved["company"], saved["role"], saved["details"]) != (company, role, details):
                abort(409)
        return redirect(url_for("job", job_id=job_id), 303)

    @app.get("/jobs/<job_id>")
    def job(job_id):
        row, pack = open_job(job_id)
        with db():
            ensure_rounds(db(), job_id, pack["questions"])
        rounds = db().execute("""SELECT r.*, c.state FROM practice_rounds r LEFT JOIN round_checkpoints c
            ON c.job=r.id AND c.expires>? WHERE r.job=? ORDER BY position""", (int(time.time()), job_id)).fetchall()
        views = [{**dict(r), "questions": json.loads(r["questions"]),
                  "status": ("Report saved" if json.loads(r["state"])["phase"]=="report" else "In progress") if r["state"] else ""} for r in rounds]
        technical_on = app.config["TECHNICAL_ROUNDS"] and app.config["WORK_SAMPLES"]
        interview, plan_days = plan_of_job(db(), row, pack, date.today()) if app.config["COACH"] else (None, [])
        return render_template("job.html", interview=interview, days=plan_days, today=date.today(), memory=coach_views["memory_view"]() if app.config["COACH"] else {},
            habit_names=HABITS, asked=kept_questions(db(), job_id) if app.config["COACH"] else [], job=row, pack=pack, rounds=views,
            exercises=exercises.choices(row["role"]) if technical_on else {},
            kinds={**KINDS, **({group.KIND: group.TITLE} if group_table() else {}), **(exercises.TYPES if technical_on else {})},
            earlier=pack.get("plan_version") != PLAN_VERSION, stale=pack.get("checked") != date.today().isoformat(),
            saved=has_saved_answers(db(), job_id, int(time.time())), plan=plan_id(pack))

    @app.post("/jobs/<job_id>/refresh")
    def refresh(job_id):
        row, original = open_job(job_id)
        if request.form.get("plan") != plan_id(original):
            abort(409, "The questions changed. Open the job again.")
        online = app.config["WEB_ENABLED"] and request.form.get("online") == "on"
        previous = [q["text"] for q in original["questions"] if q.get("round") and q["origin"] != "Reported question"]
        pack = write_plan(row["company"], row["role"], row["details"], online, previous=previous)
        with db():
            db().execute("BEGIN IMMEDIATE")
            current, latest = open_job(job_id)
            if without_own_words(latest) != without_own_words(original):
                abort(409, "The questions changed in another tab. Open the job again.")
            if latest.get("own_words"):
                pack["own_words"] = latest["own_words"]
            if has_saved_answers(db(), job_id, int(time.time())):
                old_id, job_id = job_id, uuid4().hex
                db().execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?)",
                    (job_id, row["company"], row["role"], row["details"], json.dumps(pack)))
                replace_rounds(db(), job_id, pack["questions"])
                # The new job is the one you go on with.
                set_interview_day(db(), job_id, interview_day(db(), old_id))
                set_interview_day(db(), old_id, None)
                move_questions(db(), old_id, job_id)
                if app.config["TECHNICAL_ROUNDS"] and app.config["WORK_SAMPLES"]:
                    exercises.copy_rounds(db(), old_id, job_id, pack["questions"])
            else:
                db().execute("UPDATE jobs SET pack=? WHERE id=?", (json.dumps(pack), job_id))
                replace_rounds(db(), job_id, pack["questions"])
        return redirect(url_for("job", job_id=job_id, _anchor="rounds"), 303)

    @app.post("/jobs/<job_id>/rounds")
    def more_rounds(job_id):
        if not app.config["ROOM_ENABLED"]:
            abort(404)
        row, pack = open_job(job_id)
        kind = request.form.get("kind")
        title = request.form.get("title", "").strip()
        is_technical = (app.config["TECHNICAL_ROUNDS"] and app.config["WORK_SAMPLES"] and kind in exercises.TYPES)
        people = group_table() if kind == group.KIND else []
        if (kind not in KINDS and not is_technical and not people) or not 1 <= len(title) <= 80:
            abort(400)
        selected = request.form.getlist("question")
        if request.form.get("plan") != plan_id(pack):
            abort(409, "The questions changed. Open the job again.")
        allowed = {str(i) for i in range(len(pack["questions"]))}
        if set(selected) - allowed:
            abort(400)
        chosen = [q for i, q in enumerate(pack["questions"]) if str(i) in selected]
        if is_technical:
            task = exercises.task_by_id(kind, request.form.get("exercise"))
            if not task or chosen:
                abort(400)
            chosen = exercises.questions_for_task(kind, task, app.config["FULL_PHASES"])
            source_pack = pack
        elif chosen:
            chosen = [dict(q) for q in chosen]
            source_pack = pack
            if kind == "work" and not any(q.get("exercise") for q in chosen):
                exercise = next((q["exercise"] for q in pack["questions"] if q.get("exercise")), None)
                if exercise:
                    chosen[0]["exercise"] = exercise
        else:
            previous = [q["text"] for q in pack["questions"]]
            for extra in db().execute("SELECT questions FROM practice_rounds WHERE job=? AND position>3", (job_id,)):
                previous.extend(q["text"] for q in json.loads(extra[0]))
            extra = write_plan(row["company"], row["role"], row["details"],
                               app.config["WEB_ENABLED"] and pack["online"], rounds=[("team" if people else kind, title)], previous=previous)
            chosen = group.mixed_questions(extra["questions"], pack["questions"]) if people else extra["questions"]
            source_pack = extra
        if people:
            chosen = group.share_questions(chosen, people)
        for question in chosen:
            source = next((r for r in source_pack["reports"] if r["url"] == question["source"]), None)
            if source:
                question["report"] = source
        with db():
            db().execute("BEGIN IMMEDIATE")
            if without_own_words(open_job(job_id)[1]) != without_own_words(pack):
                abort(409, "The questions changed. Open the job again.")
            ensure_rounds(db(), job_id, pack["questions"])
            number = db().execute("SELECT MAX(position)+1 FROM practice_rounds WHERE job=?", (job_id,)).fetchone()[0]
            add_round(db(), job_id, pack["questions"], number, kind, title, chosen)
        return redirect(url_for("job", job_id=job_id, _anchor="rounds"), 303)

    def open_room_job(job_id):
        row, pack = open_job(job_id)
        stage_id = request.args.get("stage")
        if stage_id is None:
            return row, pack
        stage = db().execute("SELECT * FROM practice_rounds WHERE job=? AND id=?", (job_id, stage_id)).fetchone()
        if not stage:
            abort(404)
        view = dict(stage)
        if request.endpoint == "room.page":
            rounds = db().execute("SELECT id,position,title FROM practice_rounds WHERE job=? ORDER BY position", (job_id,)).fetchall()
            view["total"] = len(rounds)
            view["next"] = next((dict(r) for r in rounds if r["position"] > view["position"]), None)
        questions = json.loads(stage["questions"])
        if view["kind"] == "work" and not any("exercise" in q for q in questions):
            saved = db().execute("SELECT state FROM round_checkpoints WHERE job=? AND expires>?",
                                 (stage_id, int(time.time()))).fetchone()
            if saved:
                pack["saved_exercise"] = (json.loads(saved["state"]).get("work") or {}).get("prompt")
        reports = {r["url"]: r for r in pack["reports"]}
        reports.update({q["source"]: q["report"] for q in questions if "report" in q})
        return row, {**pack, "stage": view, "questions": questions, "reports": list(reports.values())}


    @app.get("/jobs/<job_id>/practice/<int:number>")
    def practice(job_id, number):
        row, pack = open_job(job_id)
        if not 1 <= number <= len(pack["questions"]):
            abort(404)
        question = pack["questions"][number - 1]
        source = next((r for r in pack["reports"] if r["url"] == question["source"]), None)
        return render_template("practice.html", job=row, pack=pack, number=number, question=question, source=source, plan_id=plan_id(pack))

    @app.post("/jobs/<job_id>/words")
    def own_words(job_id):
        """Names the user wants Robin to hear in this job's interviews, like "Jest" or "svelte"."""
        open_job(job_id)
        typed = [word.strip() for word in request.form.get("words", "").split(",") if word.strip()]
        try:
            words = box_words(clean_words(box_words(typed, limit=None)))
        except ValueError:
            abort(400, "Use letters, numbers and commas. Up to 16 words.")
        if len(words) < len(box_words(typed, limit=None)):
            abort(400, "Keep the words under 300 characters, with a comma and a space between words.")
        with db():
            db().execute("BEGIN IMMEDIATE")
            _, pack = open_job(job_id)
            pack["own_words"] = words
            db().execute("UPDATE jobs SET pack=? WHERE id=?", (json.dumps(pack), job_id))
        return redirect(url_for("job", job_id=job_id, _anchor="own-words"), 303)

    @app.post("/jobs/<job_id>/delete")
    def delete(job_id):
        with db():
            db().execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return redirect(url_for("home"), 303)

    robin = figure_routes(app, db)

    def group_table():
        """The people of a group interview. An empty list when this computer has only one look."""
        return group.group_people(robin(), app.jinja_env.globals["figures"]()) if app.config["GROUP"] else []

    coach_pages, coach_views = coach_routes(db, open_job, open_room_job, write_plan)
    app.register_blueprint(coach_pages)
    room, coach = room_routes(open_room_job, app.config["SPOKEN_MODEL"], robin, group_table, coach_views["start_line"])
    app.register_blueprint(room)
    app.register_blueprint(checkpoint_routes(db, open_room_job))
    talk, talk_model = talk_routes(db, open_job, box_words, coach_views["talk_line"])
    app.register_blueprint(talk)
    app.register_blueprint(voice_routes(app, db))
    app.extensions["room_coach"] = coach
    app.extensions["talk_coach"] = talk_model
    return app

