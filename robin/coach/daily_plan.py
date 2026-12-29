"""The plan until your interview: one thing to practise each day. It is made again every day from what you really did."""
from datetime import date, timedelta

from robin.coach.practice_history import HABITS, weak_habits

DAYS_SHOWN = 7
WHOLE_INTERVIEW = ""  # The room with all questions has no round.


def init_interview_days(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS interview_days (
        job TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE, day TEXT NOT NULL)""")


def interview_day(conn, job):
    row = conn.execute("SELECT day FROM interview_days WHERE job=?", (job,)).fetchone()
    return date.fromisoformat(row[0]) if row else None


def set_interview_day(conn, job, day):
    conn.execute("DELETE FROM interview_days WHERE job=?", (job,))
    if day:
        conn.execute("INSERT INTO interview_days VALUES (?, ?)", (job, day.isoformat()))


def days_until(day, today):
    days = (day - today).days
    return {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")


def day_label(day, today):
    return {0: "Today", 1: "Tomorrow"}.get((day - today).days, f"{day:%a} {day.day} {day:%b}")


def least_practised(rounds, rows, today):
    """Rounds you never did come first, then the ones from long ago. Practice of today does not change today's plan."""
    last_day = {row["stage"]: row["day"] for row in rows if row["day"] < today}
    return sorted(rounds, key=lambda item: (last_day.get(item["id"], date.min), item["position"]))


def round_step(item, focus):
    why = f"Your answers often had no {HABITS[focus]['it']}. Here, {HABITS[focus]['try']}." if focus else "You did not practise this round lately."
    return {"title": f"Round {item['position']} · {item['title']}", "why": why, "stage": item["id"]}


def lesson_step(lesson):
    return {"title": f"Short lesson: {lesson['title']}", "why": "Robin teaches you a topic for this job.", "lesson": lesson["title"]}


def step_for(left, order, weak, lessons):
    """`left` is the number of days before the interview. So a day keeps its kind of work when tomorrow comes."""
    if left == 0:
        return {"title": "Your interview", "why": "Say your introduction once out loud. Then rest. Good luck!"}
    if left == 1:
        first = next((item for item in order if item["kind"] == "screen"), order[0])
        return {**round_step(first, None), "why": "A light day. Do one short round and write two questions for the employer."}
    if left == 2:
        return {"title": "The whole interview", "why": "All questions with a time limit, like the real day.", "stage": WHOLE_INTERVIEW}
    if left % 3 == 0 and lessons:
        return lesson_step(lessons[left // 3 % len(lessons)])
    return round_step(order[0], weak[left % len(weak)] if weak else None)


def is_done(step, rows, lessons_today, today):
    if "lesson" in step:
        return step["lesson"] in lessons_today
    return "stage" in step and any(row["day"] == today and row["stage"] == step["stage"] for row in rows)


def daily_plan(today, interview, rounds, rows, lessons=(), lessons_today=()):
    """The next days, today first. Empty without a date, without rounds, or after the interview."""
    if not interview or not rounds or interview < today:
        return []
    order = least_practised(rounds, rows, today)
    weak = weak_habits(rows)
    plan = []
    for number in range(min((interview - today).days + 1, DAYS_SHOWN)):
        day = today + timedelta(days=number)
        step = step_for((interview - day).days, order, weak, lessons)
        if step.get("stage") == order[0]["id"]:
            order = order[1:] + order[:1]
        plan.append({**step, "day": day, "label": day_label(day, today),
                     "done": number == 0 and is_done(step, rows, lessons_today, today)})
    return plan


def spoken_plan(plan, interview, today):
    """What Robin says about today, for example before a talk."""
    if not plan or interview == today:
        return "Your interview is today. " if plan else ""
    if plan[0]["done"]:
        return f"Your interview is {days_until(interview, today)}, and you did today's practice. "
    title = plan[0]["title"].replace(" · ", ", ")
    return f"Your interview is {days_until(interview, today)}. For today I picked this: {title}. "
