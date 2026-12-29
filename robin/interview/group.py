"""The group interview: two or three people with different styles. Robin leads, and each person asks their own questions."""
import re

from robin.speech.voice import uses_kokoro

KIND = "group"
TITLE = "Group interview"
LEAD, PARTNER, THIRD = "lead", "partner", "third"
PARTNER_NAMES = {"man": "Daniel", "woman": "Sofia"}
THIRD_VOICE = "bf_emma"
MOST_QUESTIONS = 6
ROLES = {
    LEAD: {"title": "Hiring manager", "skills": ("ownership", "choice"),
           "style": "a warm and calm hiring manager",
           "asks": "their own part, or how they worked with other people"},
    PARTNER: {"title": "Senior engineer", "skills": ("result", "recovery"),
              "style": "a direct senior engineer who uses few words",
              "asks": "a number, a proof, or what could go wrong"},
    THIRD: {"title": "Product lead", "skills": ("discovery",),
            "style": "a product lead who speaks for the users",
            "asks": "what the users got from it, or what the users said about it"},
}


def group_people(robin, looks):
    """Who can join on this computer. The partner has Robin's other look. The third person has only a voice."""
    other = next((look for look in looks if look["name"] != robin["name"]), None)
    if not other:
        return []
    people = [{"key": LEAD, "name": "Robin", "figure": robin["name"], "folder": robin["folder"], "voice": None},
              {"key": PARTNER, "name": PARTNER_NAMES[other["name"]], "figure": other["name"], "folder": other["folder"], "voice": None}]
    if uses_kokoro(THIRD_VOICE):
        people.append({"key": THIRD, "name": "Emma", "figure": None, "folder": None, "voice": THIRD_VOICE})
    return [{**person, "title": ROLES[person["key"]]["title"]} for person in people]


def person_for(question, load, keys):
    """The person whose topic it is. When two can ask, the one with fewer questions."""
    fits = [key for key in keys if question.get("skill") in ROLES[key]["skills"]] or keys
    return min(fits, key=lambda key: (load[key], keys.index(key)))


def share_questions(questions, people):
    """Give each question to one person, and let the people take turns."""
    keys = [person["key"] for person in people]
    load = dict.fromkeys(keys, 0)
    by_person = {key: [] for key in keys}
    for question in questions:
        fewest = min(load.values())
        free = [key for key in keys if load[key] == fewest]
        key = person_for(question, load, free)
        load[key] += 1
        by_person[key].append({**question, "person": key})
    rounds = range(max(load.values(), default=0))
    return [by_person[key][number] for number in rounds for key in keys if number < len(by_person[key])]


def mixed_questions(new, saved):
    """New questions first, then questions of the job, until there are enough for two turns each."""
    texts = {question["text"] for question in new}
    more = [question for question in saved if question["text"] not in texts and not question.get("exercise")]
    skills = {question.get("skill") for question in new}
    more.sort(key=lambda question: question.get("skill") in skills)
    return (new + more)[:MOST_QUESTIONS]


def other_person(key, keys):
    """The next person at the table. That person asks the second follow-up."""
    return keys[(keys.index(key) + 1) % len(keys)]


def next_speaker(question, keys, phase, move, extra=False):
    """Who says the next line, or None outside a group interview. `keys`: the people at the table. `extra`: the second
    follow-up is open now. The page has the same rule (next in group.js)."""
    key = question.get("person")
    if key not in keys:
        return None
    return other_person(key, keys) if phase == "follow" and (move == "probe" or extra) else key


def who_and_style(key, people_names):
    """The start of the prompt for this person, and what this person likes to ask."""
    if not key:
        return None
    role = ROLES[key]
    return f"{people_names[key]}, {role['style']} and one of the interviewers", role["asks"]


def is_person(key):
    return isinstance(key, str) and bool(re.fullmatch("|".join(ROLES), key))
