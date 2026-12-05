"""Make the saved job plan once. Only public reports can supply reported wording."""
import hashlib
import json
import re

PLAN_VERSION = 2
GUIDES = {
    "discovery": "Start with the person who does the work. Ask them to show one real case. Agree on a way to check the problem.",
    "ownership": "Describe the starting point, the part you did yourself, and what changed. Use a real example from your work.",
    "result": "Choose one sign of success. Explain how you would measure it before and after. Include a check for a side effect.",
    "choice": "Give two possible choices. Compare a cost or risk for each. Say what would make you change your mind.",
    "recovery": "Find out what changed and what is still safe. Describe one recovery step and how you would check the result.",
}

def plan_id(pack):
    content = json.dumps(pack["questions"], sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(content).hexdigest()


def job_focus(role, details):
    lines = [re.sub(r"^[\s•*–-]+", "", part).strip() for part in
             re.split(r"[\r\n;]+|(?<=[.!?])\s+", details)]
    lines = [part for part in lines if part and not part.lower().startswith(("http", "about us", "we are an equal"))]
    work = re.compile(r"\b(build|design|support|deploy|manage|work|own|teach|lead|test|drive|develop|integrate|analyze|sell|plan)\w*\b", re.I)
    lines.sort(key=lambda part: not work.search(part))
    selected = " · ".join(lines[:2])
    if len(selected) > 150:
        selected = selected[:147].rsplit(" ", 1)[0] + "…"
    return selected.strip(" .") or role


def positive_duties(details):
    parts = re.split(r"[.!?;\n]+|,?\s+but\s+", details, flags=re.I)
    negative = re.compile(r"\b(?:no|never|not|without|except|previously|unrelated|no longer|doesn['’]t|don['’]t)\b", re.I)
    return " · ".join(part for part in parts if not negative.search(part))


def prepare_plan(company, role, details, pack):
    if pack.get("plan_version") == PLAN_VERSION:
        return pack
    focus = job_focus(role, details)
    work = f'“{focus}”'
    fde = bool(re.search(r"\bfde\b|forward[- ]deployed", role, re.I))
    client = "client" if fde or re.search(r"\bclient\w*\b", details, re.I) else "team"
    skills = re.findall(r"(?<![\w])(?:Python|TypeScript|PostgreSQL|JavaScript|SQL|Java|React|Excel|Kubernetes|C\+\+|C#|RAG|API)(?![\w])", details, re.I)
    tools = " and ".join(dict.fromkeys(skills))[:80] or focus
    local = [
        (f"The job at {company} includes {work}. What would you ask the {client} first, and how would you check the need?", "discovery"),
        (f"Tell me about work you did that used {tools}. What did you do yourself, and what changed?", "ownership"),
        (f"For this job, how would you test whether {work} helped the people who used it?", "result"),
        (f"Which two ways could you approach {work}? Which would you choose, and why?", "choice"),
        (f"Think of a problem with {work}. How would you spot it early and help the {client} recover?", "recovery"),
        (f"A {client} asks you to deliver {work} earlier. What would you do first, and how would you agree on what can wait?", "choice"),
        (f"How would you hand over {work} to someone new? How would you check they can use it alone?", "result"),
        (f"Which part of {work} would you need to learn first? Tell me how you would practise and check your work.", "discovery"),
    ]
    # These are fictional exercises selected by the job text.
    duties = positive_duties(details)
    technical = fde or bool(re.search(r"\b(?:engineer|developer|architect|programmer|automation|technical)\b", role, re.I))
    if technical and re.search(r"\b(payments?|billing systems?|payment processing)\b", duties, re.I):
        local[0] = (f"A {client} reports that some payments appear twice. Who would you speak to, and what would you check first?", "discovery")
        local[2] = ("How would you show that your change reduced duplicate payments without losing valid ones?", "result")
        local[4] = ("A payment has an unknown status after a connection drops. How would you find out what happened before trying again?", "recovery")
    elif technical and re.search(r"\b(?:(?:building|construction) sites?|construction (?:crews?|firms?|companies|clients?|industry|workers?|drawings?)|jobsite crews?)\b", duties, re.I):
        local[0] = (f"On a construction site, two crews use different versions of a drawing. What would you ask the {client} before building a tool?", "discovery")
        local[2] = ("How would you check whether site crews used the current drawing and spent less time redoing work?", "result")
        local[4] = ("A site tablet loses its connection while a crew updates a drawing. How would you help them recover their work?", "recovery")
    elif technical and re.search(r"\b(ai agents?|llms?|rag)\b", duties, re.I):
        local[0] = (f"The {client} wants an AI assistant for a real workflow. What would you learn about {work} before choosing what to automate?", "discovery")
        local[2] = ("How would you choose real examples to test the assistant, including cases where it should ask a person for help?", "result")
    if re.search(r"\b(lead|staff|principal|manager|director)\b", role, re.I):
        local[6] = (f"Two people on your team disagree about {work}. What decision belongs to you, and how would you help them move forward?", "choice")
    questions = [q for q in pack["questions"] if q.get("source")]
    for text, skill in local:
        questions.append({"text": text, "origin": "App wrote this for the job", "source": None, "skill": skill, "guide": GUIDES[skill]})
    if technical and re.search(r"\bAPI\b", duties, re.I):
        questions.append({"text": f"While working on {work}, you call an API to create a ticket. The reply never arrives. What can you safely do next?",
                          "origin": "App wrote this for the job", "source": None, "skill": "recovery",
                          "guide": "Check whether the first call took effect. Retry only when you know it is safe to repeat the action.",
                          "guide_url": "https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2"})
    return {**pack, "questions": questions, "plan_version": PLAN_VERSION}
