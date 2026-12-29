"""Robin's long memory of your practice: which details your answers had. Your words are never kept here."""
import json
from datetime import date

from robin.interview.answer_review import BY_SKILL, evidence

# What Robin looks for in an answer. "it" completes "Your answers often had no ...".
HABITS = {
    "result": {"it": "number or clear result", "try": "say what changed, with a number"},
    "action": {"it": "step that you took yourself", "try": "say what you did yourself"},
    "check": {"it": "way to check the work", "try": "say how you checked it"},
    "who": {"it": "person you would ask", "try": "say who you would ask"},
    "options": {"it": "second option", "try": "name another option and what you give up"},
    "reason": {"it": "reason for the choice", "try": "say why you chose it"},
    "recover": {"it": "safe way back", "try": "say how you would undo it safely"},
}
EXERCISE_KINDS = ("coding", "design")  # Their answers have their own scores.
FEWEST_ANSWERS = 2
SMALLEST_PACE_CHANGE = 15
EASY_PACE = (100, 175)  # Words per minute. The report page has the same limits (paceTip in delivery.js).


def init_practice_history(conn):
    """`run` is the id of one practice. A practice has one row for each answered question."""
    conn.execute("""CREATE TABLE IF NOT EXISTS practice_history (
        run TEXT NOT NULL, place INTEGER NOT NULL, job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        stage TEXT NOT NULL, day TEXT NOT NULL, shown TEXT NOT NULL, missing TEXT NOT NULL, pace INTEGER,
        PRIMARY KEY (run, place))""")


def habits_in(question, kind, answers):
    """The details that these answers have, and the ones they miss."""
    if kind in EXERCISE_KINDS:
        return [], []
    wanted = [habit for habit in BY_SKILL.get(question.get("skill"), ()) if habit in HABITS]
    shown = [habit for habit in wanted if any(evidence(answer, habit) for answer in answers)]
    return shown, [habit for habit in wanted if habit not in shown]


def save_answer(conn, run, place, job, stage, day, shown, missing, pace):
    """A second report of the same practice changes the details, not the day."""
    conn.execute("""INSERT INTO practice_history VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (run, place) DO UPDATE SET shown=excluded.shown, missing=excluded.missing, pace=excluded.pace""",
                 (run, place, job, stage, day.isoformat(), json.dumps(shown), json.dumps(missing), pace))


def practice_rows(conn, job=None):
    where, values = ("WHERE job=?", (job,)) if job else ("", ())
    rows = conn.execute(f"SELECT * FROM practice_history {where} ORDER BY day, rowid", values).fetchall()
    return [{**dict(row), "day": date.fromisoformat(row["day"]),
             "shown": json.loads(row["shown"]), "missing": json.loads(row["missing"])} for row in rows]


def habit_counts(rows):
    """{habit: (answers that had it, answers that needed it)}"""
    counts = {}
    for row in rows:
        for habit in row["shown"] + row["missing"]:
            had, needed = counts.get(habit, (0, 0))
            counts[habit] = (had + (habit in row["shown"]), needed + 1)
    return counts


def weak_habits(rows):
    """Habits that half or more of the answers missed, the weakest first."""
    counts = {habit: pair for habit, pair in habit_counts(rows).items() if pair[1] >= FEWEST_ANSWERS and pair[0] * 2 <= pair[1]}
    return sorted(counts, key=lambda habit: (counts[habit][0] / counts[habit][1], -counts[habit][1]))


def average_pace(rows):
    paces = [row["pace"] for row in rows if row["pace"]]
    return round(sum(paces) / len(paces)) if paces else None


def distance_from_easy(pace):
    slowest, fastest = EASY_PACE
    return max(slowest - pace, pace - fastest, 0)


def day_name(day):
    return f"{day:%B} {day.day}"


def compare_with_earlier(rows, run):
    """What changed since the earlier practices. Each line gives the counts, so you can check it."""
    now = [row for row in rows if row["run"] == run]
    earlier = rows[:rows.index(now[0])] if now else []
    if not earlier:
        return {"better": [], "work": []}
    since = f"Before (last on {day_name(earlier[-1]['day'])})"
    better, work = [], []
    before_counts = habit_counts(earlier)
    for habit, (had, needed) in habit_counts(now).items():
        had_before, needed_before = before_counts.get(habit, (0, 0))
        if needed_before < FEWEST_ANSWERS:
            continue
        name = HABITS[habit]["it"]
        counts = f"{since}: a {name} in {had_before} of {needed_before} answers. Now: {had} of {needed}."
        if had * needed_before > had_before * needed:
            better.append(counts)
        elif had * 2 < needed:
            work.append(f"{counts} Next time, {HABITS[habit]['try']}.")
    before_pace, pace = average_pace(earlier), average_pace(now)
    if (before_pace and pace and abs(pace - before_pace) >= SMALLEST_PACE_CHANGE
            and distance_from_easy(pace) != distance_from_easy(before_pace)):
        closer = distance_from_easy(pace) < distance_from_easy(before_pace)
        (better if closer else work).append(f"{since}: about {before_pace} words per minute. Now: about {pace}.")
    return {"better": better, "work": work}


def reminder(rows):
    """One spoken line for the start of an interview, or an empty text."""
    weak = weak_habits(rows)
    if not weak:
        return ""
    habit = HABITS[weak[0]]
    return f"One thing from your earlier practice. Your answers often had no {habit['it']}. Today, {habit['try']}."


def forget_practice(conn, run=None):
    if run:
        conn.execute("DELETE FROM practice_history WHERE run=?", (run,))
    else:
        conn.execute("DELETE FROM practice_history")
