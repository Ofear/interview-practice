"""One job can have several independent practice sessions."""

import json
import secrets

KINDS = {"screen": "First conversation", "work": "Work sample", "team": "Team interview"}
SKILLS = {
    "screen": ("discovery", "ownership"),
    "work": ("choice", "recovery", "result"),
    "team": ("choice", "result", "discovery"),
}


def fresh_question(question):
    text = question.get("fresh", "")
    return {"skill": question.get("skill"), "text": text if text != question["text"] else ""}


def init_rounds(db):
    db.execute("""CREATE TABLE IF NOT EXISTS practice_rounds(
        id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
        questions TEXT NOT NULL, UNIQUE(job,position))""")
    db.execute("""CREATE TABLE IF NOT EXISTS round_checkpoints(
        job TEXT PRIMARY KEY REFERENCES practice_rounds(id) ON DELETE CASCADE,
        revision TEXT NOT NULL, expires INTEGER NOT NULL, state TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS round_slots(
        job TEXT PRIMARY KEY REFERENCES practice_rounds(id) ON DELETE CASCADE, next_key TEXT NOT NULL)""")


def practice_questions(questions, kind, previous=()):
    assigned = [q for q in questions if q.get("round") == kind]
    if assigned:
        return assigned
    # Older saved jobs have no round labels.
    counts = {}
    for question in previous:
        counts[question["text"]] = counts.get(question["text"], 0) + 1
    pool = list(reversed(questions)) if kind == "team" else questions
    pool = sorted(pool, key=lambda q: counts.get(q["text"], 0))
    by_skill = [next((q for q in pool if q.get("skill") == skill), None) for skill in SKILLS[kind]]
    picked = [q for q in by_skill if q]
    if kind == "screen":
        source = next((q for q in questions if q.get("source")), None)
        if source and source not in picked:
            picked.insert(0, source)
        if len(picked) >= 2:
            return picked
    for q in pool:
        if len(picked) >= 3:
            break
        if q not in picked:
            picked.append(q)
    return picked


def add_round(db, job_id, questions, number, kind, title, selected=None):
    if selected is None:
        prior = db.execute(
            "SELECT questions FROM practice_rounds WHERE job=? AND position<?", (job_id, number)
        )
        previous = [q for row in prior for q in json.loads(row[0])]
        selected = practice_questions(questions, kind, previous)
    db.execute(
        """INSERT OR IGNORE INTO practice_rounds VALUES(?,?,?,?,?,?)""",
        (secrets.token_hex(16), job_id, number, kind, title, json.dumps(selected)),
    )


def ensure_rounds(db, job, questions):
    existing = {row[0] for row in db.execute("SELECT position FROM practice_rounds WHERE job=?", (job,))}
    for number, (kind, title) in enumerate(KINDS.items(), 1):
        if number in existing:
            continue
        add_round(db, job, questions, number, kind, title)


def exercise_for(pack):
    questions = pack["questions"]
    return next((q["exercise"] for q in questions if q.get("exercise")),
                pack.get("saved_exercise") or "")


def replace_rounds(db, job_id, questions):
    ensure_rounds(db, job_id, questions)
    for number, kind in enumerate(KINDS, 1):
        rows = practice_questions(questions, kind)
        db.execute("UPDATE practice_rounds SET questions=? WHERE job=? AND position=?",
                   (json.dumps(rows), job_id, number))


def has_saved_answers(db, job_id, now):
    return bool(db.execute("""
        SELECT 1 FROM checkpoints WHERE job=? AND expires>?
        UNION ALL SELECT 1 FROM round_checkpoints c JOIN practice_rounds r ON c.job=r.id
            WHERE r.job=? AND c.expires>? LIMIT 1""", (job_id, now, job_id, now)).fetchone())
