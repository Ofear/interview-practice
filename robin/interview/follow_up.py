"""Choose one point worth checking before the interview changes topic."""
import re

from robin.interview.answer_review import NUMBER, evidence

PERCENTAGE = re.compile(rf"\b{NUMBER}\s*(?:%|percent\b)", re.I)
CORRECTED = re.compile(r"\b(?:i (?:was wrong|meant|misspoke|take that back)|actually[, ]+i|let me (?:correct|change)|correction|i need to correct|what i meant|that was wrong)\b", re.I)
RISK = re.compile(r"\b(?:skip(?:ping)? (?:the |all )?(?:tests?|checks?|review|validation)|(?:ignore|delete|discard) (?:all |the |call )*(?:data|records?|recordings?|errors?|logs?|evidence)|assume (?:it|everything|that|the)|without (?:checking|testing|validation)|no need to (?:test|check))\b", re.I)
UNCLEAR = re.compile(r"\b(?:never measured|didn['’]t (?:measure|check|test)|not sure (?:how|why)|no idea how|don't know how|haven't checked|no data|did not (?:measure|check|test))\b", re.I)


def open_point(words):
    if CORRECTED.search(words):
        return "correction"
    risk = RISK.search(words)
    if risk and not re.search(r"(?:not|never|wouldn't|don't|avoid)\s+$", words[:risk.start()], re.I):
        return "risk"
    if UNCLEAR.search(words):
        return "evidence"
    return ""


def answer_detail(words):
    statements = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", words.strip()):
        if sentence.endswith("?"):
            continue
        part = sentence.strip(" ,.;")
        if not 3 <= len(part.split()) <= 22 or len(part) > 150:
            continue
        if re.match(r"(?:if\b|can I\b|let me know\b|thanks?\b)", part, re.I):
            continue
        statements.append(part)
    for part in statements:
        if evidence(part, "result") or PERCENTAGE.search(part):
            return part
    for part in statements:
        if any(evidence(part, key) for key in ("action", "check", "reason", "who")):
            return part
    return next((s for s in statements if re.search(r"\b(?:I|we) \w+ed\b", s, re.I)), "")


def grounded_probe(words, point):
    # Used only when the local writer cannot finish a question in time.
    if point == "correction":
        if UNCLEAR.search(words):
            return "Which part of your earlier result can you still support with what you measured?"
        return "What changed your mind, and how would you check the new approach?"
    if point == "risk":
        action = RISK.search(words)[0].lower()
        return f"If you {action}, what evidence would you have that the result is right?"
    if point == "evidence":
        return "What could you check now to find out?"
    phrase = answer_detail(words)
    figures = PERCENTAGE.findall(phrase)
    if len(figures) == 1:
        return f"How did you get the figure of {figures[0]}?"
    if phrase:
        return f'You said, “{phrase}”. How did you check that?'
    return ""
