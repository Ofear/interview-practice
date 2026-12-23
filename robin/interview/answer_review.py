"""Compare visible answer details. These checks never score a person's ability."""
import http.client
import re


# Read numbers as people say them. Keep original text for quotations.
NUMBER_WORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million)"
NUMBER = rf"(?:\d+(?:[.,]\d+)*|{NUMBER_WORD}(?:(?:[- ]| and ){NUMBER_WORD}){{0,5}})"
UNIT = r"(?:%|percent|seconds?|minutes?|hours?|days?|tickets?|errors?|requests?|customers?|dollars?|milliseconds?|ms)"
METRIC = r"(?:errors?|failures?|time|latency|wait|costs?|rate|speed|requests?|tickets?|throughput|revenue|sales|calls|delay)"
CHANGE = r"(?:(?:cut|raised|reduced|increased|decreased|fell|dropped|grew|improved|rose|shrank)\b|"+METRIC+r"\s+(?:went|changed)\b)"
RATE = r"(?:\s*(?:per|each|a|an|/)\s*(?:second|minute|hour|day|week|month|year|shift|request|user)s?)?"
QUANTIFIED = rf"\b{CHANGE}[^.!?]{{0,45}}?\b(?:from {NUMBER}\s*(?:{UNIT})?{RATE}\s+to {NUMBER}|{NUMBER}\s*{UNIT}(?!\w))"
OBSERVED = r"\b(?:(?:the |our )?(?:clients?|customers?|users?|operators?|team|staff|crews?) (?:adopted|started using|switched to|stopped using|could now)\s+\w+|(?:the |our )?(?:errors|failures|complaints|duplicates) (?:stopped|disappeared|ceased)\b)"
SAVED = rf"\bsaved (?:us |me |the team |about |around )*{NUMBER}\s*{UNIT}(?!\w)"

SAFE_RETRY = (r"\b(?:reus(?:e|ed)|us(?:e|ed)|send|sent) (?:the )?(?:same|original) (?:idempotency key|request id)\b"
              r"|\b(?:check(?:ed)?|look(?:ed)? up|query|queried|verify|verified) (?:the |whether the )?(?:original |first |existing )"
              r"(?:request|ticket|operation|payment|transaction)(?: status)?\b")
RULES = {
    "action": ("You named a step you took.", "Name one step you took yourself.",
               r"\bI (?:personally )?(?:built|coded|automated|assembled|coordinated|owned|organized|organised|presented|coached|translated|inspected|audited|produced|tuned|debugged|wrote|designed|implemented|tested|added|measured|checked|interviewed|created|asked|changed|fixed|led|deployed|compared|traced|reduced|cut|taught|reviewed|spoke to|met with|ran|made|set up|shipped|worked on|helped)\s+\w+"),
    "result": ("You gave a result with a number.", "Give a result someone can check. What changed?",
               QUANTIFIED + "|" + SAVED + "|" + OBSERVED),
    "check": ("You described a way to check your work.", "Say what you would check and what you would compare it with.",
              r"\b(?:I|we) (?:(?:would|will|can) )?(?:measure[d]?|compar(?:e|ed)|monitor(?:ed)?|test(?:ed)?|check(?:ed)?|track(?:ed)?|review(?:ed)?) (?:the |a |our |whether |if |how |each |both )?\w+(?: \w+)?"),
    "who": ("You named someone you would learn from.", "Say who you would ask. Give one question you would ask them.",
            r"\b(?:ask(?:ed)?|interview(?:ed)?|observe[d]?|watch(?:ed)?|spoke to|speak to|talk(?:ed)? (?:to|with)|met with) (?:the |a |two |our |each )?(?:users?|operators?|customers?|clients?|managers?|engineers?|team|clerks?|workers?|staff|nurses?|teachers?|students?|drivers?|foremen|contractors?)\b"),
    "reason": ("You explained a reason for your choice.", "Give a reason for the choice you made.",
               r"\b(?:because|so that|in order to) (?:[\w'-]+\s+){1,6}[\w'-]+"),
    "options": ("You described a second option.", "Name another option and explain what you give up.",
                r"\b(?:instead of|rather than|(?:alternative|other (?:option|choice)) (?:was|is|would be)|compared (?:it )?(?:with|to)|versus)\s+[\w'-]+"
                r"|\b(?:I|we) (?:considered|compared|chose between) (?:[\w+#'-]+\s+){1,5}(?:and|or)\s+[\w+#'-]+"),
    "safe_retry": ("You described a check on the first request or reuse of its identifier.",
                   "Check whether the first request took effect. If the service supports safe repeats, explain how you would repeat the same operation.", SAFE_RETRY),
    "recover": ("You named a way to recover or avoid a repeat.", "Describe a safe recovery step and how you would check it.",
                r"\b(?:roll(?:ed)? back|restore[d]? (?:the |a )?backup|disable[d]? the feature)\b|" + SAFE_RETRY),
}
BY_SKILL = {"discovery": ("who", "check"), "ownership": ("action", "result"), "result": ("check", "result"),
            "choice": ("options", "reason"), "recovery": ("recover", "check")}


QUOTED = re.compile(r"""“[^”]*”|"[^"]*"|(?<!\w)‘[^’]*’|(?<!\w)'[^']+'(?!\w)""")
CLAUSES = re.compile(r"(?<=[.!?])\s+|[;\r\n]+|,?\s+\b(?:but|whereas)\b\s+|\s+and\s+(?=(?:I|we|they|did not|didn[\'’]t)\b)", re.I)
DENIED = re.compile(r"\b(?:never|not|cannot|nobody|no one|didn['’]t|wasn['’]t|couldn['’]t|wouldn['’]t)\b", re.I)
PROPOSED = re.compile(r"\b(?:if|suppose|imagine|would|could|might|will|goal|aim|target|hope|wish|"
                      r"wanted to|plan(?:ned)? to|expect(?:ed)? to|intend(?:ed)? to|trying to)\b", re.I)
REPORTED = re.compile(r"\b(?:said|says|told me|claimed|quoted|suggested)\b", re.I)


def usable_clauses(answer, key):
    # Remove quoted speech before splitting so another speaker's words cannot become evidence.
    for unquoted in QUOTED.split(answer):
        for part in CLAUSES.split(unquoted):
            part = part.strip(" ,")
            if not part or REPORTED.search(part) or DENIED.search(part):
                continue
            if key in ("action", "result") and PROPOSED.search(part):
                continue
            yield part


PAIRED_DETAILS = {
    "options": (r"\bI (?:would |will )?(?:start with|choose|prefer)\b",
                r"\bI (?:would |will )?(?:still )?(?:keep|use|try) [^.!?]{2,80}? as (?:a |the )?(?:backup|second (?:check|choice|option))\b"),
    "check": (r"\bI (?:would |will )?(?:write down|observe|watch|record) (?:what|how|whether)\b",
              r"\bDid they (?:check|compare|verify) (?:that |whether )?[^.!?]{3,160}\?"),
}


def evidence(answer, key):
    if key in PAIRED_DETAILS:
        start, detail = PAIRED_DETAILS[key]
        saw_start = False
        for part in usable_clauses(answer, key):
            if saw_start and (match := re.search(detail, part, re.I)):
                return match.group()
            saw_start = saw_start or bool(re.search(start, part, re.I))
    for part in usable_clauses(answer, key):
        match = re.search(RULES[key][2], part, re.I)
        if match:
            return part if len(part) <= 220 else match.group()
    return ""


def checked_quote(quote, answer, key):
    if not isinstance(quote, str) or not 8 <= len(quote) <= 220:
        return ""
    if not any(quote in part for part in usable_clauses(answer, key)):
        return ""
    if key in ("action", "result", "safe_retry", "recover") and not evidence(quote, key):
        return ""
    return quote


def evidence_label(key, quote):
    if key == "result" and not re.search(QUANTIFIED + "|" + SAVED, quote, re.I):
        return "You described an outcome someone could observe."
    return RULES[key][0]


def compare_answers(question, before, after, coach=None):
    keys = BY_SKILL.get(question.get("skill"), ("action", "reason", "check", "result"))
    if question.get("guide_url") == "https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2":
        keys = ("safe_retry",)
    old = {k: evidence(before, k) for k in keys}
    new = {k: evidence(after, k) for k in keys}
    same = " ".join(before.casefold().split()) == " ".join(after.casefold().split())
    method = "Checked details in your words."
    if coach and not same and not any(new[k] and not old[k] for k in keys):
        try:
            details = coach.compare(question["text"], before, after, {k: RULES[k][1] for k in keys})
            for k in keys:
                pair = details[k]
                earlier = checked_quote(pair["earlier"], before, k)
                later = checked_quote(pair["later"], after, k)
                if pair["earlier"] and not earlier:
                    continue
                old[k] = old[k] or earlier
                new[k] = new[k] or later
            method = "Local AI and word checks. Quotes come from your confirmed answers."
        except (OSError, http.client.HTTPException, TypeError, ValueError, KeyError, IndexError):
            pass
    added = []
    for key in keys:
        if not new[key]:
            continue
        label = evidence_label(key, new[key])
        if key == "result" and old[key] and label == RULES[key][0] and evidence_label(key, old[key]) != label:
            added.append({"label": "You added a number to your result.", "quote": new[key]})
        if not old[key]:
            added.append({"label": label, "quote": new[key]})
    missing = [{"label": RULES[k][1], "previous": old[k]} for k in keys if not new[k]]
    if same:
        summary = "The words are the same."
    elif added:
        summary = "The new answer includes more detail on these points."
    else:
        summary = "The wording changed. I could not confirm a new detail on the points I checked."
    if not missing:
        missing.append({"label": "Try a fresh example for this question. Explain one limit of your answer.", "previous": ""})
    return {"method": method, "summary": summary, "better": added, "work": missing}
