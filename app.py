import json
import os
import secrets
import signal
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from uuid import UUID, uuid4

from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from waitress import serve

from interview_rounds import KINDS, add_round, ensure_rounds, init_rounds
from checkpoints import MAX_BYTES, checkpoint_routes, init_checkpoints
from question_plan import plan_id, prepare_plan
from research import build_pack
from room import PCM_LIMIT, room_routes


def create_app(database=None, web_enabled=None):
    app = Flask(__name__)
    app.config.update(TRUSTED_HOSTS=["localhost", "127.0.0.1"],
                      MAX_CONTENT_LENGTH=48_000, SESSION_COOKIE_SAMESITE="Strict",
                      WORK_SAMPLES=os.getenv("INTERVIEW_WORK_SAMPLES", "1") != "0",
                      HANDS_FREE=os.getenv("INTERVIEW_HANDS_FREE", "1") != "0",
                      HUMAN_AVATAR=os.getenv("INTERVIEW_HUMAN_AVATAR", "1") != "0",
                      SPOKEN_MODEL=os.getenv("INTERVIEW_SPOKEN_MODEL", "1") != "0",
                      DIALOGUE=os.getenv("INTERVIEW_DIALOGUE", "1") != "0",
                      FAST_TURNS=os.getenv("INTERVIEW_FAST_TURNS", "1") != "0",
                      NATURAL_MOTION=os.getenv("INTERVIEW_NATURAL_MOTION", "1") != "0",
                      FIRST_WORD_LIPS=os.getenv("INTERVIEW_FIRST_WORD_LIPS", "1") != "0",
                      SPEAKING_AVATAR=os.getenv("INTERVIEW_SPEAKING_AVATAR", "1") != "0",
                      CALL_TOOLS=os.getenv("INTERVIEW_CALL_TOOLS", "1") != "0",
                      ROOM_ENABLED=os.getenv("INTERVIEW_ROOM", "1") != "0",
                      JOB_WORDS_ENABLED=os.getenv("INTERVIEW_JOB_WORDS", "1") != "0",
                      TIMED_ENABLED=os.getenv("INTERVIEW_TIMED_ROOM", "1") != "0",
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
            if request.endpoint in ("room.hear", "room.live"):
                request.max_content_length = PCM_LIMIT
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
        original = json.loads(row["pack"])
        if original.get("plan_version") and db().execute(
                "SELECT 1 FROM checkpoints WHERE job=? AND expires>?", (job_id, int(time.time()))).fetchone():
            return row, original
        pack = prepare_plan(row["company"], row["role"], row["details"], original)
        if pack is not original:
            with db():
                db().execute("UPDATE jobs SET pack=? WHERE id=? AND pack=?",
                             (json.dumps(pack), job_id, row["pack"]))
        return row, pack

    @app.get("/")
    def home():
        jobs = db().execute("SELECT id, company, role FROM jobs ORDER BY rowid DESC").fetchall()
        return render_template("home.html", jobs=jobs, entry=uuid4().hex, enabled=app.config["WEB_ENABLED"])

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
            pack = build_pack(company, role, details, online)
            with db():
                db().execute("INSERT OR IGNORE INTO jobs VALUES (?, ?, ?, ?, ?)",
                             (job_id, company, role, details, json.dumps(pack)))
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
        return render_template("job.html", job=row, pack=pack, rounds=views, kinds=KINDS)

    @app.post("/jobs/<job_id>/rounds")
    def more_rounds(job_id):
        if not app.config["ROOM_ENABLED"]:
            abort(404)
        _, pack = open_job(job_id)
        kind = request.form.get("kind")
        title = request.form.get("title", "").strip()
        if kind not in KINDS or not 1 <= len(title) <= 80:
            abort(400)
        selected = request.form.getlist("question")
        allowed = {str(i) for i in range(len(pack["questions"]))}
        if set(selected) - allowed:
            abort(400)
        chosen = [q for i, q in enumerate(pack["questions"]) if str(i) in selected]
        with db():
            db().execute("BEGIN IMMEDIATE")
            ensure_rounds(db(), job_id, pack["questions"])
            number = db().execute("SELECT MAX(position)+1 FROM practice_rounds WHERE job=?", (job_id,)).fetchone()[0]
            add_round(db(), job_id, pack["questions"], number, kind, title, chosen or None)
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
        return row, {**pack, "stage": view, "questions": json.loads(stage["questions"])}


    @app.get("/jobs/<job_id>/practice/<int:number>")
    def practice(job_id, number):
        row, pack = open_job(job_id)
        if not 1 <= number <= len(pack["questions"]):
            abort(404)
        question = pack["questions"][number - 1]
        source = next((r for r in pack["reports"] if r["url"] == question["source"]), None)
        return render_template("practice.html", job=row, pack=pack, number=number, question=question, source=source, plan_id=plan_id(pack))

    @app.post("/jobs/<job_id>/delete")
    def delete(job_id):
        with db():
            db().execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return redirect(url_for("home"), 303)

    room, coach = room_routes(open_room_job)
    app.register_blueprint(room)
    app.register_blueprint(checkpoint_routes(db, open_room_job))
    app.extensions["room_coach"] = coach
    return app


if __name__ == "__main__":
    def shutdown(_signal, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    port = int(os.getenv("INTERVIEW_PORT", "8765"))
    print(f"Interview practice is ready at http://127.0.0.1:{port}", flush=True)
    app = create_app()
    try:
        serve(app, host="127.0.0.1", port=port, threads=6, max_request_body_size=PCM_LIMIT,
              inbuf_overflow=PCM_LIMIT + 1)
    finally:
        app.extensions["room_coach"].close()
