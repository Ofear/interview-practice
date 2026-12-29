"""You and Robin work on one exercise together. She asks about your last step, and she can add a small part herself."""
import re

LONGEST_QUOTE = 120
LONGEST_NAME = 40
ARROW = re.compile(r"\s*(?:->|→)\s*")
LINK_NOTE = re.compile(r"\s:\s.*$")
CODE_STEPS = (
    (r"^\s*(?:for|while)\b|\.forEach\(|\.map\(", "How many times does this run when the input is big?"),
    (r"\b(?:sort|sorted)\s*\(|\.sort\(", "What does the sorting cost, and do you need it?"),
    (r"\bset\(|new Set\(|=\s*\{\s*\}|\bdict\(|new Map\(|defaultdict\(|Counter\(", "Why did you pick this structure?"),
    (r"^\s*(?:if|elif|else if|\}\s*else if)\b", "Which input goes into this branch?"),
    (r"^\s*return\b", "What does this give back for the smallest input?"),
    (r"^\s*(?:def|function|const \w+ = \(|class)\b", "What is the job of this part?"),
)
PART_STEPS = (
    (r"cache|redis|cdn", "What happens when the data in {part} is old?"),
    (r"queue|kafka|stream", "What happens when {part} fills faster than the next part can work?"),
    (r"balancer|gateway", "What happens when one server behind {part} stops?"),
    (r"database|\bdb\b|sql|postgres|store|storage", "Which data do you keep in {part}, and how do you find one record?"),
    (r"worker|job", "What happens when {part} stops in the middle of a job?"),
    (r"model|llm|\bai\b", "How do you know that the answers of {part} are good?"),
)


def new_lines(before, after):
    old = [line.strip() for line in before.splitlines()]
    added = []
    for line in after.splitlines():
        if line.strip() in old:
            old.remove(line.strip())
        elif line.strip():
            added.append(line)
    return added


def is_comment(line):
    return bool(re.match(r"\s*(?:#|//)", line))


def code_question(before, after, asked):
    for line in reversed([line for line in new_lines(before, after) if not is_comment(line)]):
        for pattern, question in CODE_STEPS:
            text = f"“{line.strip()[:LONGEST_QUOTE]}” {question}"
            if re.search(pattern, line) and not any(old.endswith(question) for old in asked):
                return text
    return ""


def links_in(text):
    """Each pair of parts that a line connects. "A -> B -> C" has two pairs. In "A -> B : why", the why is a note."""
    pairs = []
    for line in text.splitlines():
        if ARROW.search(line):
            parts = [part.strip(" []")[:LONGEST_NAME] for part in ARROW.split(LINK_NOTE.sub("", line)) if part.strip(" []")]
            pairs += list(zip(parts, parts[1:]))
    return pairs


def design_question(before, after, asked):
    old = {part.casefold() for pair in links_in(before) for part in pair}
    old_links = [(start.casefold(), end.casefold()) for start, end in links_in(before)]
    pairs = [(start, end) for start, end in links_in(after) if (start.casefold(), end.casefold()) not in old_links]
    for pair in reversed(pairs):
        for part in reversed(pair):
            question = next((text.format(part=part) for words, text in PART_STEPS if re.search(words, part, re.I)), "")
            if question and part.casefold() not in old and question not in asked:
                return question
    for start, end in reversed(pairs):
        question = f"What does {start} send to {end}, and what happens when {end} is slow?"
        if question not in asked:
            return question
    return ""


def step_question(kind, before, after, asked):
    """One question about what you just added, or an empty text when there is nothing new to ask."""
    question = code_question if kind == "coding" else design_question
    return question(before, after, asked)


def code_part(task, text, language):
    mark = "//" if language == "javascript" else "#"
    case = next((case.rstrip(".") for case in task["edge_cases"] if case.rstrip(".") not in text), None)
    if not case:
        return None
    line = f"{mark} Robin: please check this case: {case}"
    return {"text": text.rstrip() + "\n\n" + line + "\n", "say": f"I added a case at the end of your code. {case}. What should your code return there?"}


def design_part(task, text):
    """A link from the checked example that your board does not have yet, next to a part that you already drew."""
    known = {part.casefold() for pair in links_in(text) for part in pair}
    missing = [pair for pair in links_in("\n".join(task["example_links"]))
               if not {part.casefold() for part in pair} <= known]
    if not missing:
        return None
    link = next((pair for pair in missing if {part.casefold() for part in pair} & known), missing[0])
    your_names = {part.casefold(): part for pair in links_in(text) for part in pair}
    start, end = [your_names.get(part, part[0].upper() + part[1:]) for part in link]
    return {"text": (text.rstrip() + f"\n{start} -> {end}").strip(), "say": f"I connected {start} to {end}. Do you agree, or do you want it in another place?"}


def robins_part(kind, task, text, language="python"):
    """What Robin adds to your work, or None when she has nothing to add. She never writes the solution."""
    return code_part(task, text, language) if kind == "coding" else design_part(task, text)
