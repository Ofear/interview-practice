"""After a real interview: the questions they asked you become practice for the next round."""
import re

from robin.interview.answer_review import BY_SKILL, RULES

MOST_QUESTIONS = 12
LONGEST_QUESTION = 300
ORIGIN = "Asked in your interview"
SKILL_WORDS = (
    ("recovery", r"\b(?:fail\w*|wrong|broke\w*|outage|incident|debug\w*|mistakes?|bugs?|went down)\b"),
    ("choice", r"\b(?:why|choose|chose|decid\w+|trade-?offs?|compare|better|prefer|versus)\b"),
    ("result", r"\b(?:measur\w+|metrics?|impact|results?|numbers?|success\w*|improv\w+|performance)\b"),
    ("discovery", r"\b(?:clients?|customers?|users?|requirements?|stakeholders?|learn\w*)\b"),
)
# "They asked me to explain X" is a question. "They asked me to wait" is not.
TASKS = r"to (?:explain|describe|tell|walk|talk|design|write|solve|compare|give|show|name|introduce)"
TOLD = re.compile(r"\b(?:they|the interviewers?|the (?:hiring )?manager|the recruiter) (?:also |then |first )?(?:asked|wanted to know)(?: me)?\s+"
                  rf"(?P<rest>(?:about|how|why|what|when|where|which|who|if|whether|{TASKS})\b(?:[^.?!]|\.(?=\w)){{4,220}})", re.I)
NOT_REAL = re.compile(r"\b(?:what if|if|do you think|did|have|imagine|suppose|maybe)\b[^.?!]*$", re.I)
TO_YOU = (("i am", "you are"), ("i'm", "you're"), ("i've", "you've"), ("i'd", "you'd"), ("i was", "you were"), ("am i", "are you"),
          ("myself", "yourself"), ("mine", "yours"), ("my", "your"), ("me", "you"), ("i", "you"))


def init_asked_questions(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS asked_questions (
        job TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, text TEXT NOT NULL, PRIMARY KEY (job, text))""")


def questions_from(text):
    """One question on each line, without its number or dash."""
    questions = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d{1,2}[.)])\s*", "", line).strip()
        question = line[:1].upper() + line[1:]
        if len(line) >= 5 and question not in questions:
            questions.append(question)
    return questions


def said_to_you(words):
    """"how I test my code" -> "how you test your code"."""
    swaps = dict(TO_YOU)
    pattern = r"\b(?:" + "|".join(mine for mine, _ in TO_YOU) + r")\b"
    return re.sub(pattern, lambda found: swaps[found.group().lower()], words.replace("’", "'"), flags=re.I)


def questions_in_talk(words):
    """"They asked me how I test my code" -> a question that Robin can ask."""
    return [f"In your interview they asked you {said_to_you(found['rest'].strip(' ,'))}. What is your answer now?"
            for found in TOLD.finditer(words) if not NOT_REAL.search(words[:found.start()])]


def keep_questions(conn, job, questions):
    """Save new questions until the list is full. Returns how many were added."""
    known = kept_questions(conn, job)
    new = [text for text in dict.fromkeys(questions) if text not in known][:max(0, MOST_QUESTIONS - len(known))]
    conn.executemany("INSERT INTO asked_questions VALUES (?, ?)", [(job, text) for text in new])
    return len(new)


def has_room(conn, job):
    return len(kept_questions(conn, job)) < MOST_QUESTIONS


def move_questions(conn, old_job, new_job):
    conn.execute("UPDATE asked_questions SET job=? WHERE job=?", (new_job, old_job))


def kept_questions(conn, job):
    return [row[0] for row in conn.execute("SELECT text FROM asked_questions WHERE job=? ORDER BY rowid", (job,))]


def skill_of(text):
    return next((skill for skill, words in SKILL_WORDS if re.search(words, text, re.I)), "ownership")


def practice_question(text):
    skill = skill_of(text)
    return {"text": text, "skill": skill, "origin": ORIGIN, "source": None, "round": "team",
            "guide": " ".join(RULES[key][1] for key in BY_SKILL[skill])}


def job_post_with_questions(details, asked):
    """The local AI reads what they asked, so its new questions go one step further."""
    return f"{details}\n\nThe company already asked in the first interview: " + " ".join(asked)
