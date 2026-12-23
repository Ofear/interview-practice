"""Prepared follow-ups and tips for an answer, with help from the local model."""
import http.client
import re
import time

from robin.interview.answer_review import evidence

FOCUS = {
    "own_part": ("What part did you do yourself, if any?", "Make your part clear. You can also say who else did the work."),
    "result": ("What happened next? How did you check the result?", "Give one result you could check. Say what you compared it with."),
    "first_step": ("What would you check first, and who would you ask?", "Name the first check and the person who could help."),
    "tradeoff": ("What other option did you consider, and why?", "Compare two choices. Give one reason for your choice."),
    "example": ("Can you give one real example from your own experience?", "Choose one event you remember. Explain what happened."),
}


def follow_for_skill(skill, answer):
    if skill == "choice" and not (evidence(answer, "options") and evidence(answer, "reason")):
        return "tradeoff"
    if skill == "ownership" and not evidence(answer, "action"):
        return "own_part"
    if skill == "result" and not (evidence(answer, "check") and evidence(answer, "result")):
        return "result"
    if skill == "ownership" and not evidence(answer, "result"):
        return "result"
    if skill in ("discovery", "recovery") and not evidence(answer, "check"):
        return "first_step"
    return "example"


def coach_turn(coach, role, background, question, answer, *, fast=False, skill=None, coach_wait_ms=750):
    if fast and skill == "choice" and evidence(answer, "options") and evidence(answer, "reason"):
        return {"follow": "What change would make the other option a better choice?",
                "tip": "Name one condition that could change your decision.",
                "mode": "Prepared coaching prompt", "quote": ""}
    prepared = None
    if (re.search(r"\b(?:we|our team) (?:built|fixed|deployed|shipped|moved|tested|designed|planned|launched|introduced|reviewed|helped|handled)\b", answer, re.I)
            and not re.search(r"\b(?:I|my|mine)\b", answer, re.I)):
        prepared = "own_part"
    elif len(answer.split()) <= 3 or re.fullmatch(r"(?:I (?:do not|don't) know|I(?:'m| am) (?:not sure|unsure))[.! ]*", answer, re.I):
        prepared = "example"
    elif re.search(r"\bI (?:built|designed|added|implemented|wrote|shipped)\b", answer, re.I) and not re.search(
            r"\d|\b(?:because|result|reduced|increased|test(?:ed|s)?|compared|checked|measured|saved)\b", answer, re.I):
        prepared = "result"
    elif re.search(r"\bI (?:chose|picked|selected)\b", answer, re.I) and re.search(r"\bbecause\b", answer, re.I):
        prepared = "tradeoff"
    elif re.search(r"\bI (?:interviewed|observed|spoke to) (?:the |our )?(?:users|client|team|operators)\b", answer, re.I):
        prepared = "result"
    if prepared:
        follow, tip = FOCUS[prepared]
        return {"follow": follow, "tip": tip, "mode": "Prepared coaching prompt", "quote": ""}
    mode = "Local AI"
    quote = ""
    try:
        if fast and not coach_wait_ms:
            raise TimeoutError("Speech input used the model wait time")
        options = {"deadline": time.monotonic() + coach_wait_ms / 1000} if fast else {}
        choice = coach.choose(role, background, question, answer, **options)
        focus = choice["focus"]
        candidate_quote = choice.get("quote")
        if isinstance(candidate_quote, str) and 3 <= len(candidate_quote) <= 140 and candidate_quote in answer:
            quote = candidate_quote
        if focus not in FOCUS:
            raise ValueError("Unknown focus")
    except (OSError, http.client.HTTPException, KeyError, ValueError, TypeError, IndexError):
        mode = "Prepared coaching prompt"
        words = answer.lower().split()
        focus = follow_for_skill(skill, answer) if fast else ("own_part" if "we" in words else "example")
    follow, tip = FOCUS[focus]
    return {"follow": follow, "tip": tip, "mode": mode, "quote": quote}
