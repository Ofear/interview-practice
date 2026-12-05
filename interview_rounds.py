"""One job can have several independent practice sessions."""

import json
import re
import secrets

from question_plan import job_focus

KINDS = {"screen": "First conversation", "work": "Work sample", "team": "Team interview"}
SKILLS = {
    "screen": ("discovery", "ownership"),
    "work": ("choice", "recovery", "result"),
    "team": ("choice", "result", "discovery"),
}


FRESH_PROMPTS = {
    "discovery": "A user says the change missed their main problem. What would you ask them to show you?",
    "ownership": "Think of a different project. Which decision was yours and what happened?",
    "result": "A small trial looks good. How would you find out whether the improvement lasts?",
    "choice": "Your first option is no longer available. What else would you try, and why?",
    "recovery": "A change worked in a trial but fails for one team. What will you check first?",
}


def fresh_question(question):
    skill = question.get("skill")
    return {"skill": skill, "text": FRESH_PROMPTS.get(skill, "Give a different example. How would you check the result?")}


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
    # Later rounds prefer questions that have had less practice.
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


def exercise_for(job):
    role = job["role"]
    work = job_focus(role, job["details"]).replace(". · ", ". ").rstrip(".")
    if re.search(r"engineer|developer|programmer|automation|data scientist|architect", role, re.I):
        return (
            f"Design a small solution for this part of the {role} job: {work}. "
            "Write steps or pseudocode. Show one sample input, the result you expect, and a case that could fail."
        )
    return (
        f"Prepare a short work sample for this part of the {role} job: {work}. "
        "Write what you would deliver, the first three steps and how you would check the result."
    )
