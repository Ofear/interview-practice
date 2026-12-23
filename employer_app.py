"""Separate loopback service for a hiring rehearsal with sample data."""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from waitress import serve

from employer_progress import SCHEMA as PROGRESS_SCHEMA, STAGES, issue, load_progress, update_progress
from live_words import LiveWords
from job_words import JobWordReader, terms_for
from room import PCM_LIMIT
from figures import DEFAULT, FIGURES
from speaking_avatar import interviewer_speech
from room_engine import Speech

WEEK = 7 * 24 * 3600
RATINGS = ("Shown", "Partly shown", "Needs more evidence")
DECISIONS = ("Ask for a work sample", "Invite to another interview", "Close this interview")
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reviewers(id TEXT PRIMARY KEY, secret TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL, company TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES reviewers(id),
    role TEXT NOT NULL, plan TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS interviews(id TEXT PRIMARY KEY, round_id TEXT NOT NULL REFERENCES rounds(id),
    expires INTEGER NOT NULL, consent INTEGER, return_hash TEXT, answers TEXT, review TEXT, decision TEXT, note TEXT,
    revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS access(interview TEXT NOT NULL REFERENCES interviews(id) ON DELETE CASCADE,
    actor TEXT NOT NULL, event TEXT NOT NULL, at INTEGER NOT NULL);
"""


def connect(database):
    db = sqlite3.connect(database, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA secure_delete=ON")
    return db


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def provision(database, company, name):
    code = secrets.token_urlsafe(32)
    with closing(connect(database)) as db, db:
        db.execute("INSERT INTO reviewers VALUES(?,?,?,?)", (secrets.token_hex(16), digest(code), name, company))
    return code


def purge(database):
    with closing(connect(database)) as db, db:
        db.execute("DELETE FROM interviews WHERE expires<=?", (int(time.time()),))


def create_employer_app(database):
    app = Flask(__name__)
    app.jinja_env.globals["robin"] = lambda: FIGURES[DEFAULT]
    app.config.update(TRUSTED_HOSTS=["127.0.0.2"], SESSION_COOKIE_NAME="avatar_employer",
                      SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=2_000_000, MAX_FORM_MEMORY_SIZE=2_000_000, WORK_SAMPLES=os.getenv("INTERVIEW_WORK_SAMPLES", "1") != "0",
                      HANDS_FREE=os.getenv("INTERVIEW_HANDS_FREE", "1") != "0",
                      HUMAN_AVATAR=os.getenv("INTERVIEW_HUMAN_AVATAR", "1") != "0",
                      FAST_TURNS=os.getenv("INTERVIEW_FAST_TURNS", "1") != "0",
                      NATURAL_MOTION=os.getenv("INTERVIEW_NATURAL_MOTION", "1") != "0",
                      FACE=os.getenv("INTERVIEW_FACE", "flashhead"),
                      FIRST_WORD_LIPS=os.getenv("INTERVIEW_FIRST_WORD_LIPS", "1") != "0",
                      SPEAKING_AVATAR=os.getenv("INTERVIEW_SPEAKING_AVATAR", "1") != "0",
                      CALL_TOOLS=os.getenv("INTERVIEW_CALL_TOOLS","1") != "0")
    with closing(connect(database)) as db, db:
        db.executescript(SCHEMA + PROGRESS_SCHEMA)
        if "return_hash" not in {column["name"] for column in db.execute("PRAGMA table_info(interviews)")}:
            db.execute("ALTER TABLE interviews ADD COLUMN return_hash TEXT")
        db.execute("INSERT OR IGNORE INTO settings VALUES('key',?)", (secrets.token_hex(32),))
        app.secret_key = db.execute("SELECT value FROM settings WHERE key='key'").fetchone()[0]
    app.jinja_env.filters["utc"] = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    purge(database)
    speech, reader = Speech(), JobWordReader()

    captions=LiveWords(speech.new_decoder, PCM_LIMIT)

    def invite_code(key):
        signature = hmac.new(app.secret_key.encode(), ("invite:" + key).encode(), "sha256").hexdigest()
        return key + "." + signature

    @app.before_request
    def begin():
        if request.endpoint == "static":
            return
        g.db = connect(database)
        if request.method == "POST":
            if request.endpoint in ("hear", "live"):
                request.max_content_length = PCM_LIMIT
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                abort(403)
            token = request.headers.get("X-Room-Token") or request.form.get("token", "")
            if not token or not hmac.compare_digest(token.encode(), session.get("token", "").encode()):
                abort(403)
            g.db.execute("BEGIN IMMEDIATE")
        session.setdefault("token", secrets.token_hex(24))

    @app.teardown_request
    def close(_error):
        if "db" in g:
            g.db.close()

    @app.after_request
    def finish(response):
        if "db" in g and g.db.in_transaction:
            if response.status_code < 400:
                g.db.commit()
            else:
                g.db.rollback()
        response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff"})
        return response

    def reviewer():
        row = g.db.execute("SELECT id,name,company FROM reviewers WHERE id=?", (session.get("reviewer"),)).fetchone()
        if row is None:
            abort(403)
        return row

    def interview(key=None, required=True):
        applicant = key is None
        key = session.get("applicant") if applicant else key
        row = g.db.execute("""SELECT i.*,r.role,r.plan,r.owner,v.company,v.name,
            COALESCE(rs.stage,'Interview') AS stage, COALESCE(rs.minutes,45) AS minutes,
            COALESCE(si.position,1) AS position, COALESCE(si.series,i.id) AS series FROM interviews i
            JOIN rounds r ON r.id=i.round_id JOIN reviewers v ON v.id=r.owner LEFT JOIN round_settings rs ON rs.round_id=r.id
            LEFT JOIN interview_series si ON si.interview=i.id WHERE i.id=? AND i.expires>?""",
            (key, int(time.time()))).fetchone()
        if row and applicant and row["consent"] is not None:
            secret = session.get("return_code", "")
            if not hmac.compare_digest(row["return_hash"] or "", digest(secret)):
                row = None
        if not row:
            if required:
                abort(404)
            return None
        if not applicant and row["owner"] != reviewer()["id"]:
            abort(404)
        return row

    def audit(row, actor, event):
        g.db.execute("INSERT INTO access VALUES(?,?,?,?)", (row["id"], actor, event, int(time.time())))

    def field(name, limit, required=True, preserve_space=False):
        value = request.form.get(name, "")
        if not preserve_space or not value.strip():
            value = value.strip()
        if len(value) > limit or (required and not value):
            abort(400)
        return value

    def page(view, **values):
        return render_template("employer.html", view=view, stages=STAGES, ratings=RATINGS, decisions=DECISIONS, **values)

    @app.get("/")
    def home():
        if "reviewer" in session:
            return redirect(url_for("desk"))
        if "applicant" in session:
            return redirect(url_for("applicant"))
        return page("login")

    @app.get("/join")
    def join():
        return page("login")

    @app.post("/login")
    def login():
        code = field("code", 160)
        user = g.db.execute("SELECT id FROM reviewers WHERE secret=?", (digest(code),)).fetchone()
        returning = None
        if user:
            role, key = "reviewer", user["id"]
        elif code.startswith("return."):
            key = code.split(".")[1]
            row = g.db.execute("SELECT * FROM interviews WHERE id=? AND return_hash=? AND expires>?",
                               (key, digest(code), int(time.time()))).fetchone()
            if not row:
                abort(403)
            role, returning = "applicant", code
            audit(row, role, "returned to interview")
        else:
            key = code.split(".")[0]
            if not hmac.compare_digest(invite_code(key).encode(), code.encode()):
                abort(403)
            row = g.db.execute("SELECT * FROM interviews WHERE id=? AND consent IS NULL AND expires>?", (key, int(time.time()))).fetchone()
            if not row:
                abort(403)
            role = "applicant"
            audit(row, role, "opened invite")
        session.clear()
        session.update(token=secrets.token_hex(24), **{role: key})
        if returning:
            session["return_code"] = returning
        return redirect(url_for("home"), 303)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("join"), 303)

    @app.get("/desk")
    def desk():
        who = reviewer()
        rounds = g.db.execute("SELECT r.id,r.role,COALESCE(s.stage,'Interview') AS stage FROM rounds r LEFT JOIN round_settings s ON s.round_id=r.id WHERE owner=? ORDER BY r.rowid DESC", (who["id"],)).fetchall()
        seats = g.db.execute("""SELECT i.id,i.answers IS NOT NULL AS submitted,i.consent IS NOT NULL AS claimed,r.role FROM interviews i
            JOIN rounds r ON r.id=i.round_id WHERE r.owner=? AND i.expires>? ORDER BY i.rowid DESC""",
            (who["id"], int(time.time()))).fetchall()
        return page("desk", who=who, rounds=rounds, seats=seats, make_code=invite_code)

    @app.post("/rounds")
    def new_round():
        who = reviewer()
        role = field("role", 120)
        stage = field("stage",80,False) or "Interview"
        minutes = request.form.get("minutes","45")
        if minutes not in ("30","45","60"):
            abort(400)
        plan = []
        for n in range(8):
            skill, question, guide = (field(f"{name}{n}", limit, False) for name, limit in
                                      (("skill", 100), ("question", 500), ("guide", 600)))
            follow=field(f"follow{n}",500,False)
            work=field(f"work{n}",1500,False)
            if any((skill, question, guide, follow, work)):
                if not all((skill, question, guide)):
                    abort(400)
                plan.append(dict(skill=skill, question=question, guide=guide, follow=follow, work=work))
        if not plan:
            abort(400)
        key=secrets.token_hex(16)
        g.db.execute("INSERT INTO rounds VALUES(?,?,?,?)", (key, who["id"], role, json.dumps(plan)))
        g.db.execute("INSERT INTO round_settings VALUES(?,?,?)",(key,stage,int(minutes)))
        return redirect(url_for("desk"), 303)

    @app.post("/rounds/<key>/invite")
    def invite(key):
        if not g.db.execute("SELECT 1 FROM rounds WHERE id=? AND owner=?", (key, reviewer()["id"])).fetchone():
            abort(404)
        issue(g.db,key,int(time.time())+WEEK)
        return redirect(url_for("desk"), 303)

    @app.post("/reports/<key>/next-round")
    def next_round(key):
        row=interview(key)
        if row["decision"] not in DECISIONS[:2]:
            abort(409,"Record the next step before creating the next invite.")
        target=field("round",64)
        if not g.db.execute("SELECT 1 FROM rounds WHERE id=? AND owner=? AND role=? COLLATE NOCASE",(target,row["owner"],row["role"])).fetchone():
            abort(404)
        g.db.execute("INSERT OR IGNORE INTO interview_series VALUES(?,?,?)",(key,row["series"],row["position"]))
        next_seat=g.db.execute("SELECT interview FROM interview_series WHERE series=? AND position=?",
                               (row["series"],row["position"]+1)).fetchone()
        if not next_seat:
            issue(g.db,target,int(time.time())+WEEK,row["series"],row["position"]+1)
        return redirect(url_for("desk"),303)

    @app.post("/interview/progress")
    def progress():
        row=interview()
        if row["consent"] is None or row["answers"] is not None:
            abort(409)
        return {"version":update_progress(g.db,row,request.get_json())}

    def show_report(row, staff):
        plan = json.loads(row["plan"])
        answers = json.loads(row["answers"]) if row["answers"] else []
        review = json.loads(row["review"]) if row["review"] else []
        rounds = g.db.execute("""SELECT r.id,r.role,COALESCE(s.stage,'Interview') AS stage FROM rounds r
            LEFT JOIN round_settings s ON s.round_id=r.id WHERE owner=? AND r.role=? COLLATE NOCASE""",(row["owner"],row["role"])).fetchall() if staff else []
        history = g.db.execute("""SELECT si.interview,si.position,COALESCE(s.stage,'Interview') AS stage
            FROM interview_series si JOIN interviews i ON i.id=si.interview JOIN rounds r ON r.id=i.round_id
            LEFT JOIN round_settings s ON s.round_id=r.id WHERE si.series=? AND r.owner=? AND i.expires>?
            ORDER BY si.position""",(row["series"],row["owner"],int(time.time()))).fetchall() if staff else []
        return page("report", row=row, plan=plan, answers=answers, review=review, staff=staff, rounds=rounds, history=history)

    @app.get("/interview")
    def applicant():
        row = interview(required=False)
        if row is None:
            session.pop("applicant", None)
            session.pop("return_code", None)
            return page("login", message="This interview is closed or this link has been used. Open a new invite or enter your private return code.")
        if row["consent"] is None:
            return page("consent", row=row, missing_audio=speech.missing_files())
        if row["answers"] is not None:
            audit(row, "applicant", "read own report")
            return show_report(row, False)
        if app.config["FAST_TURNS"]:
            speech.warm_output()
            speech.warm_input(reader if os.getenv("INTERVIEW_JOB_WORDS", "1") != "0" else None)
        return page("answer", row=row, plan=json.loads(row["plan"]), saved=load_progress(g.db,row["id"]))

    @app.post("/interview/accept")
    def accept():
        row = interview()
        if request.form.get("consent") != "yes":
            abort(400)
        if row["consent"] is None:
            code = "return." + row["id"] + "." + secrets.token_urlsafe(32)
            g.db.execute("UPDATE interviews SET consent=?,return_hash=? WHERE id=?",
                         (int(time.time()), digest(code), row["id"]))
            session["return_code"] = code
            session["voice_interview"] = request.form.get("voice") == "yes"
            audit(row, "applicant", "agreed to sample interview")
        return redirect(url_for("applicant"), 303)

    def check_revision(row):
        if request.form.get("revision") != str(row["revision"]):
            abort(409, "The answers changed. Open the report again.")

    @app.post("/interview/answers")
    def save_answers():
        row = interview()
        if row["consent"] is None:
            abort(403)
        check_revision(row)
        plan = json.loads(row["plan"])
        old = json.loads(row["answers"]) if row["answers"] else []
        progress=load_progress(g.db,row["id"])
        if not old and request.form.get("draft_version","0")!=str(progress["version"]):
            abort(409,"A newer copy of your answers is saved. Reopen the room.")
        answers = []
        for i in range(len(plan)):
            current = field(f"answer{i}", 4000, False)
            first = old[i]["first"] if old else current
            updated = old[i]["updated"] if old and current == old[i]["current"] else int(time.time())
            item=dict(first=first,current=current,updated=updated)
            previous = old[i] if old else {}
            for name,limit in (("follow",4000),("work",8000)):
                value=field(f"{name}{i}",limit,False,preserve_space=name=="work") if f"{name}{i}" in request.form else previous.get(name,"")
                if value and not plan[i].get(name):
                    abort(400)
                if value or name in previous:
                    item[name]=value
                    item["first_"+name]=previous.get("first_"+name, previous.get(name, "") if old else value)
                    if value!=previous.get(name,""):
                        item["updated"]=int(time.time())
            if previous.get("unasked") or request.form.get(f"unasked{i}")=="yes":
                if not any(item.get(k) for k in ("current","follow","work")):
                    item["unasked"]=True
            if old and "at" in previous:
                item["at"]=previous["at"]
            elif not old and str(i) in progress["responses"]:
                item["at"]=progress["responses"][str(i)].get("at",0)
            answers.append(item)
        if answers != old:
            g.db.execute("""UPDATE interviews SET answers=?,revision=revision+1,review=NULL,decision=NULL,note=NULL
                WHERE id=?""", (json.dumps(answers), row["id"]))
            g.db.execute("DELETE FROM interview_progress WHERE interview=?", (row["id"],))
            audit(row, "applicant", "corrected answers" if old else "submitted confirmed answers")
        return redirect(url_for("applicant"), 303)

    @app.get("/reports/<key>")
    def report(key):
        row = interview(key)
        audit(row, row["owner"], "read employer report")
        return show_report(row, True)

    @app.post("/reports/<key>/review")
    def save_review(key):
        row = interview(key)
        check_revision(row)
        if not row["answers"]:
            abort(409)
        notes = []
        for i, answer in enumerate(json.loads(row["answers"])):
            evidence=[answer.get(k,"") for k in ("current","follow","work")]
            if not any(evidence):
                notes.append(dict(rating="Not asked" if answer.get("unasked") else "Skipped", quote="", feedback=""))
                continue
            rating = field(f"rating{i}", 40)
            quote = field(f"quote{i}", 4000)
            if rating not in RATINGS or not any(quote in text for text in evidence):
                abort(400, "Choose exact words from the latest answer.")
            notes.append(dict(rating=rating, quote=quote, feedback=field(f"feedback{i}", 600)))
        decision, note = field("decision", 50), field("note", 600)
        if decision not in DECISIONS:
            abort(400)
        g.db.execute("UPDATE interviews SET review=?,decision=?,note=?,revision=revision+1 WHERE id=?",
                     (json.dumps(notes), decision, note, key))
        audit(row, row["owner"], "recorded human review")
        return redirect(url_for("report", key=key), 303)

    @app.post("/interview/delete")
    @app.post("/reports/<key>/delete")
    def delete(key=None):
        row = interview(key)
        if request.form.get("delete") != "yes":
            abort(400)
        g.db.execute("DELETE FROM interviews WHERE id=?", (row["id"],))
        if key is None:
            session.clear()
        return redirect(url_for("home"), 303)

    def spoken_plan():
        row = interview()
        if row["consent"] is None or row["answers"] is not None:
            abort(403)
        # Release the write lock while the local engines run.
        g.db.commit()
        return row, json.loads(row["plan"])

    def plan_terms(row, plan):
        text = " ".join(question.get(key, "") for question in plan for key in ("skill", "question", "follow", "work", "guide"))
        return terms_for({"role": row["role"], "details": text})

    @app.post("/interview/hear")
    def hear():
        row, plan = spoken_plan()
        if request.mimetype != "application/octet-stream":
            abort(415)
        pcm = request.get_data()
        if not pcm or len(pcm) % 2 or len(pcm) > PCM_LIMIT:
            abort(400)
        terms = plan_terms(row, plan)
        try:
            draft = speech.hear(pcm)
            if os.getenv("INTERVIEW_JOB_WORDS", "1") != "0":
                draft = reader.read(pcm, draft, terms)
            return {"text": draft}
        except Exception:
            return {"error": "Speech is unavailable. Type your answer."}, 503

    @app.post("/interview/live-words")
    def live():
        row, plan=spoken_plan()
        recording=request.headers.get("X-Recording","")
        part=request.headers.get("X-Part","")
        mode=request.headers.get("X-Mode")
        if not re.fullmatch(r"[a-f0-9-]{36}",recording) or not re.fullmatch(r"[0-9]{1,4}",part):
            abort(400)
        key=(row["id"],session["token"],recording)
        if mode=="cancel":
            captions.discard(key)
            return {"text":""}
        pcm=request.get_data()
        if mode not in ("more","end") or request.mimetype!="application/octet-stream" or len(pcm)%2 or (not pcm and mode!="end"):
            abort(400)
        words=plan_terms(row, plan)
        check=(lambda audio,draft: reader.read(audio,draft,words)) if (words or reader.fluent) and os.getenv("INTERVIEW_JOB_WORDS","1")!="0" else None
        try:
            return {"text":captions.read(key,int(part),pcm,mode=="end",check)}
        except ValueError:
            abort(409)
        except Exception:
            captions.discard(key)
            return {"error":"Live words unavailable"},503

    @app.post("/interview/speak")
    def speak():
        _, plan = spoken_plan()
        data = request.get_json()
        n = data.get("index") if isinstance(data, dict) else None
        if type(n) is not int or not 0 <= n < len(plan):
            abort(400)
        try:
            part = data.get("part","question")
            if part not in ("question","follow","work") or not plan[n].get(part):
                return {"error":"No such question"},400
            return interviewer_speech(speech, plan[n][part])
        except Exception:
            return {"error": "Sound is unavailable. Read the question on screen."}, 503

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reviewer", nargs=2, metavar=("COMPANY", "NAME"))
    args = parser.parse_args()
    root = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-employer"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = root / "hiring.sqlite3"
    app = create_employer_app(database)
    if args.reviewer:
        print(provision(database, *args.reviewer))
    else:
        def clean_expired():
            while True:
                time.sleep(60)
                purge(database)
        threading.Thread(target=clean_expired, daemon=True).start()
        serve(app, host="127.0.0.2", port=int(os.getenv("EMPLOYER_PORT", "8766")), threads=6,
              max_request_body_size=PCM_LIMIT, inbuf_overflow=PCM_LIMIT + 1)
