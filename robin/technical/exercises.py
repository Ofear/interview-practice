"""Practice exercises. Keep solutions and hidden tests on the server."""
import json
import re
import threading

from robin.interview.rounds import add_round
from robin.technical.code_runner import languages, run_cases
from robin.technical.coding_problems import PROBLEMS, problem_by_id
from robin.technical.design_prompts import prompt_by_id, prompts_for_role

TYPES = {"coding": "Coding", "design": "System design"}
RUNNING = threading.BoundedSemaphore(1)
TECHNICAL_ROLE = re.compile(
    r"software|developer|programmer|devops|\bsre\b|site reliability|forward deployed|data (engineer|scientist)"
    r"|\b(ai|ml|machine[ -]learning|backend|back-end|frontend|front-end|full[ -]?stack|platform|cloud|infrastructure"
    r"|security|mobile|qa|test) engineer|\b(software|solutions?|cloud) architect", re.I)


def choices(role):
    return {kind: [(p["id"], p["title"]) for p in items]
            for kind, items in (("coding", PROBLEMS), ("design", prompts_for_role(role)))}


def pick_for_job(options, job_id):
    """The same job always gets the same task; different jobs spread over the bank."""
    return options[int(job_id[:8], 16) % len(options)]


def copy_rounds(db, from_job, to_job, questions):
    """A refreshed copy keeps the coding and design rounds of the job it copies, with the same tasks."""
    marks = ", ".join("?" * len(TYPES))
    rows = db.execute(f"SELECT kind, title, questions FROM practice_rounds WHERE job=? AND kind IN ({marks}) ORDER BY position",
                      (from_job, *TYPES)).fetchall()
    for kind, title, saved in rows:
        number = db.execute("SELECT MAX(position)+1 FROM practice_rounds WHERE job=?", (to_job,)).fetchone()[0]
        add_round(db, to_job, questions, number, kind, title, json.loads(saved))


def add_default_rounds(db, job_id, role, questions, full=False):
    """A new job for a technical role gets one coding and one design round after the usual rounds."""
    kinds = {row[0] for row in db.execute("SELECT kind FROM practice_rounds WHERE job=?", (job_id,))}
    if not TECHNICAL_ROLE.search(role or "") or kinds & set(TYPES):
        return
    for kind, options in choices(role).items():
        task_id, title = pick_for_job(options, job_id)
        number = db.execute("SELECT MAX(position)+1 FROM practice_rounds WHERE job=?", (job_id,)).fetchone()[0]
        add_round(db, job_id, questions, number, kind, TYPES[kind] + " · " + title,
                  questions_for_task(kind, task_by_id(kind, task_id), full))


def task_by_id(kind, key):
    if kind == "coding":
        return problem_by_id(key)
    if kind == "design":
        return prompt_by_id(key)


EDGE_WORDS = ["empty", "null", "none", "duplicate", "duplicates", "repeat", "repeats", "same", "negative", "zero", "0",
              "single", "one item", "one element", "sorted", "unsorted", "missing", "end of the list"]
SIZE_WORDS = ["size", "large", "how many", "length", "range", "limit", "up to", "max", "maximum", "million", "thousand",
              "10,000", "constraint", "bound"]
METHOD_WORDS = ["hash", "map", "dictionary", "dict", "set", "two pointers", "pointer", "sort", "sorting", "stack", "queue",
                "heap", "binary search", "window", "dfs", "bfs", "depth-first", "breadth-first", "recursion", "recursive",
                "dynamic programming", "dp", "memo", "greedy", "graph", "tree", "prefix", "counter", "count"]
COST_WORDS = ["o(", "big o", "linear", "constant time", "logarithmic", "log n", "quadratic", "n squared", "n log n"]
PLAIN_COSTS = {"O(n)": ["linear"], "O(1)": ["constant"], "O(log n)": ["logarithmic"], "O(n^2)": ["quadratic", "n squared"],
               "O(n log n)": ["n log n"]}


def words(label, *lists):
    return {"label": label, "words": [word for group in lists for word in group]}


def check(label, name):
    return {"label": label, "check": name}


def best_time_words(task):
    best = task["best"]["time"].split(",")[0].strip()
    return [best, best.replace(" ", "")] + PLAIN_COSTS.get(best, [])


def coding_phases(task):
    """The coding interview phases from the 2026 research: rubric signals per phase, 35 of 45 minutes."""
    example = task["examples"][0]
    return [
        dict(key="clarify", name="Clarify", minutes=3, area="Problem solving", skill="discovery",
             text=f'Here is {task["title"]}. Before you solve it, what do you want to ask about the input?',
             guide="Ask about empty or tiny input, repeats and size. Here: " + "; ".join(c.rstrip(".") for c in task["constraints"]) + ".",
             signals=[words("Asked a clarifying question", ["?", "can the", "can it", "is the", "is it", "are there",
                                                             "do we", "does it", "what if", "should i", "how big", "how large",
                                                             "want to know", "wonder", "whether"]),
                      words("Named an edge case", EDGE_WORDS),
                      words("Checked the input size or range", SIZE_WORDS)]),
        dict(key="approach", name="Approach", minutes=6, area="Communication", skill="choice",
             text=f'What is your approach to {task["title"]}, before you write code? Start simple, then improve it.',
             guide=f'{task["hints"][0]} A simple first try costs {task["brute"]["time"]}; the best known is {task["best"]["time"]}.',
             signals=[words("Named a method", METHOD_WORDS),
                      words("Compared it with a simple first try", ["brute", "naive", "every pair", "all pairs", "nested",
                                                                     "better", "faster", "improve", "instead"]),
                      words("Used an example to explain", ["example", "for instance", "e.g.", "suppose", "imagine"])]),
        dict(key="code", name="Code", minutes=15, area="Code quality", skill="result",
             text=f'Write {task["function"]} in the editor and run the tests. Say what each part does as you go.',
             guide=task["hints"][1],
             signals=[check("Saved a solution", "solution"),
                      check("Half or more of the tests pass", "tests_half"),
                      check("All tests pass", "tests_all")]),
        dict(key="test", name="Test", minutes=5, area="Verification", skill="recovery",
             text="Walk your code through the example and one edge case. What does it return at each step?",
             guide=f'Example: {example["input"]} → {example["output"]}. Edge case: {task["edge_cases"][0]}.',
             signals=[words("Traced the example", ["example", "returns", "return", "output", "gives", "step", "trace", "first", "then"]),
                      words("Tested an edge case", EDGE_WORDS),
                      check("Ran the tests", "tests_ran")]),
        dict(key="complexity", name="Complexity", minutes=2, area="Problem solving", skill="result",
             text="What are the time and space costs of your solution? Why?",
             guide=f'Best known: {task["best"]["time"]} time and {task["best"]["space"]} space. A simple first try is {task["brute"]["time"]}.',
             signals=[words("Gave a time cost", COST_WORDS),
                      words("Gave a space cost", ["space", "memory", "extra", "storage"]),
                      words("Matched the best known time", best_time_words(task))]),
        dict(key="follow_up", name="Follow-up", minutes=4, area="Problem solving", skill="choice",
             text=task["follow_up"],
             guide=f'Compare the cost with {task["best"]["time"]} time and {task["best"]["space"]} space.',
             signals=[words("Proposed a change", ["would", "could", "instead", "switch", "change", "use"]),
                      words("Named what it costs", ["trade-off", "tradeoff", "but", "cost", "slower", "faster", "memory",
                                                    "space", "downside", "lose"]),
                      words("Gave the new cost", COST_WORDS + ["constant"])]),
    ]


def design_phases(task):
    """The system design phases from the 2026 research (Hello Interview timings), 43 of 45 minutes."""
    store = next((t["why"] for t in task["topics"] if "data" in t["name"].lower()), task["non_functional"][-1])
    trade_off_guide = "Weigh both sides, then choose and say why."
    if len(task["trade_offs"]) > 1:
        trade_off_guide += " Another trade-off here: " + task["trade_offs"][1]
    return [
        dict(key="requirements", name="Requirements", minutes=5, area="Scoping", skill="discovery",
             text=f'Let us design {task["title"]}. What must it do first, and which quality needs matter most?',
             guide=task["functional"][0] + " " + task["non_functional"][0],
             signals=[words("Named the main features", ["user", "users", "create", "must", "feature", "support"]),
                      words("Named a quality need", ["latency", "fast", "available", "availability", "uptime", "consistent",
                                                    "consistency", "durable", "reliable", "scale", "ms", "p99", "secure"]),
                      words("Set the scope", ["out of scope", "not in scope", "later", "priority", "mvp", "skip", "focus"])]),
        dict(key="estimates", name="Estimates", minutes=3, area="Scale", skill="result",
             text="How much traffic and data do you expect? Do the rough numbers out loud.",
             guide=" ".join(task["estimates"][:2]),
             signals=[check("Used numbers", "numbers"),
                      words("Gave a request rate", ["per second", "/s", "qps", "rps", "per day", "a day", "per month",
                                                    "a month", "requests", "peak"]),
                      words("Gave a storage size", ["gb", "tb", "pb", "mb", "bytes", "storage", "disk"])]),
        dict(key="api", name="API", minutes=5, area="Interface design", skill="choice",
             text="Which API calls does it need? Name the method, the path, the input and the output.",
             guide="One call per main feature: " + "; ".join(task["functional"][:3]),
             signals=[words("Named a method", ["get /", "post /", "put /", "delete /", "patch /", "rpc", "grpc", "graphql", "endpoint"]),
                      words("Named a path", [" /"]),
                      words("Named the input or output", ["returns", "return", "response", "request", "body", "input", "output",
                                                          "param", "field", "json", "status"])]),
        dict(key="data_model", name="Data model", minutes=3, area="Data design", skill="choice",
             text="What are the main entities, and how do you store them?",
             guide=store,
             signals=[words("Named an entity", ["table", "entity", "entities", "record", "row", "document", "schema", "model",
                                                "collection", "field", "column"]),
                      words("Named a key", ["key", "id", "primary", "index", "partition", "shard"]),
                      words("Picked a store", ["sql", "postgres", "mysql", "nosql", "dynamodb", "cassandra", "redis", "key-value",
                                               "key value", "s3", "blob", "database", "mongodb", "bigtable"])]),
        dict(key="high_level", name="High-level design", minutes=12, area="Architecture", skill="result", board=True,
             text="Draw the main parts on the board with ->. Then walk me through one request.",
             guide="For example: " + task["example_links"][0],
             signals=[check("Drew at least two links on the board", "links"),
                      words("Named the main parts", ["cache", "queue", "load balancer", "server", "database", "db", "service",
                                                     "cdn", "worker", "storage", "gateway"]),
                      words("Walked through a request", ["request", "goes", "sends", "then", "reads", "writes", "flow", "hits"])]),
        dict(key="deep_dive", name="Deep dive", minutes=10, area="Depth", skill="recovery", board=True,
             text=task["deep_dives"][0],
             guide=task["non_functional"][0],
             signals=[words("Named a risk or bottleneck", ["bottleneck", "fail", "failure", "hot", "slow", "overload", "down",
                                                           "crash", "contention", "spike", "outage", "single point", "lag"]),
                      words("Gave a fix", ["cache", "replica", "replicas", "shard", "partition", "queue", "retry", "rate limit",
                                           "batch", "index", "cdn", "failover", "backup", "counter"]),
                      check("Covered half of the design topics", "topics")]),
        dict(key="trade_offs", name="Trade-offs", minutes=5, area="Trade-offs", skill="choice",
             text=task["trade_offs"][0],
             guide=trade_off_guide,
             signals=[words("Compared two options", ["vs", "versus", "instead of", "compared", "over", "rather than"]),
                      words("Named a cost", ["but", "cost", "downside", "slower", "harder", "complex", "expensive", "lose",
                                             "risk", "trade-off"]),
                      words("Chose with a reason", ["because", "so that", "i would", "i'd", "choose", "pick", "prefer"])]),
    ]


def phase_questions(kind, task, brief):
    phases = coding_phases(task) if kind == "coding" else design_phases(task)
    questions = []
    for number, phase in enumerate(phases, 1):
        text, guide, skill = phase.pop("text"), phase.pop("guide"), phase.pop("skill")
        questions.append(dict(text=text, guide=guide, skill=skill, source=None, round=kind,
                              origin="Practice exercise · " + task["title"], task_id=task["id"], exercise=brief,
                              phase=dict(phase, number=number, count=len(phases))))
    return questions


def questions_for_task(kind, task, full=False):
    if kind == "coding":
        example = task["examples"][0]
        brief = (task["statement"] + "\n\nExample\n" + example["input"] + " → " + example["output"]
                 + "\n\n" + "\n".join(task["constraints"]))
        steps = [(f'For {task["title"]}, how would you solve the example by hand?', task["hints"][0]),
                 (f'Walk me through {task["function"]}. What happens at the limits?', task["edge_cases"][0]),
                 (task["follow_up"], f'Compare the cost with {task["best"]["time"]} time and {task["best"]["space"]} space.')]
    else:
        brief = task["brief"] + "\n\n" + "\n".join(task["facts"])
        steps = [(f'What must your {task["title"]} support first, and at what scale?', task["functional"][0]),
                 (task["deep_dives"][0], task["non_functional"][0]),
                 (task["trade_offs"][0], task["estimates"][0])]
    if full:
        return phase_questions(kind, task, brief)
    return [dict(text=text, guide=guide, skill=skill, source=None, round=kind,
                 origin="Practice exercise · " + task["title"], task_id=task["id"], exercise=brief)
            for (text, guide), skill in zip(steps, ("discovery", "choice", "result"))]


def task_for(pack):
    kind = pack.get("stage", {}).get("kind")
    if kind in TYPES and pack["questions"]:
        return task_by_id(kind, pack["questions"][0].get("task_id"))


def panel_data(pack):
    task = task_for(pack)
    if not task:
        return None
    if "starter" in task:
        return {"title": task["title"], "starter": {lang: task["starter"][lang] for lang in languages()},
                "hints":task["hints"], "examples":task["examples"]}
    return {"title": task["title"], "topics": task["topics"], "example":task["example_links"][0]}


def check_code(task, language, code):
    if language not in languages() or not code.strip():
        return {"error": "Choose an available language and enter a solution."}
    if not RUNNING.acquire(blocking=False):
        return {"error": "A test is still running. Try again in a moment."}
    try:
        result = run_cases(language, code, task["function"], task["tests"], task["any_order"])
    finally:
        RUNNING.release()
    if "error" in result:
        return {"error":result["error"]}
    rows = result["results"]
    return {"passed":sum(row["passed"] for row in rows), "total":len(rows),
            "examples":rows[:task["visible"]], "hint":task["edge_cases"][0] if not all(r["passed"] for r in rows) else task["follow_up"]}


def work_question(text):
    """Find a decision in the solution, independent of its first line."""
    body = re.sub(r"(?m)^\s*(?://|#).*?$", "", text)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    for match, focus in ((r"\breturn\s*(?:\[\s*\]|None|null|false)\s*;?\s*$", "Which input should produce that empty result?"),
                         (r"\b(?:if|filter|where)\b", "What happens to a record just outside this rule?"),
                         (r"->|→", "What happens if the next service is slow or unavailable?"),
                         (r"\b(?:for|while|map)\b", "How does this step change as the input grows?"),
                         (r"\b(?:test|check|compare|count|measure)\w*\b", "What result would tell you this check failed?")):
        key = next((line for line in reversed(lines) if re.search(match, line, re.I)), None)
        if key:
            return f'“{key[:132]}” {focus}'
    key = max(lines or [text.strip()], key=len)
    return f'“{key[:132]}” Which example would show whether this works?'
