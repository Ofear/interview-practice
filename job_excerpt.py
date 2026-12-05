"""Show a line from the pasted posting when it addresses the candidate's question."""
import re

TOPICS = (
    (r"\b(?:programming languages?|what languages?|which languages?)\b",
     r"\b(?:python|javascript|typescript|java|rust|kotlin|golang|ruby|sql|english|hebrew|arabic|french|spanish)\b"),
    (r"\b(?:salary|pay|paid|compensation|shekels?|ils|usd)\b|₪",
     r"\b(?:salar(?:y|ies)|compensation|base pay|hourly pay|pay (?:range|band|rate|scale)|"
     r"(?:we pay|pays?|paid) (?:up to |from |between )?(?:[$₪€£]|\d)|"
     r"\d[\d,.k ]* (?:shekels?|ils|usd|dollars?)\b)|[$₪€£]\s*\d"),
    (r"\b(?:how often|how many (?:days|times))\b.*\b(?:office|team meet|on[- ]site)\b",
     r"\b(?:team meets?|meet(?:s)? (?:at|in)|in (?:the|our) office)\b.*\b(?:once|twice|weekly|daily|every|[0-9]+|one|two|three|four|five)\b"),
    (r"\b(?:remote|hybrid|office|on[- ]site|location|based(?!\s+on\b))\b",
     r"\b(?:remote|hybrid|on[- ]site|based in|work from home|team meets? (?:at|in)|in (?:the|our) office|office(?:s)? (?:is|are|in|days)|location)\b"),
    (r"\b(?:benefits?|vacation|holidays?|leave)\b",
     r"\b(?:benefits?|vacation|holidays?|(?:annual|parental|paid|sick|family) leave)\b"),
    (r"\b(?:experience|seniority|years)\b", r"\b(?:experience|seniority|years (?:of|in|working))\b"),
    (r"\b(?:interview|hiring|recruitment)\b.*\b(?:process|rounds?|stages?|steps?)\b|"
     r"\b(?:rounds?|stages?|interviews?)\b", r"\b(?:interviews?|interviewing|hiring process|recruitment process)\b"),
)
STOP = set("what will would about does have with that they this there role company should your their which "
           "where when much many here from need work know like could team tell please position".split())


def posting_excerpt(question, posting):
    lines = [line.strip() for line in re.split(r"[\r\n]+|(?<=[.!?])\s+", posting) if line.strip()]
    if not lines:
        return ""
    words = set(re.findall(r"[\w+#-]{3,}", question.casefold())) - STOP
    context = r"\b(?:because|given (?:my|our|that)|based on|considering (?:my|our))\b"
    focus = re.sub("^"+context+r"[^,?]*,\s*", "", question, count=1, flags=re.I)
    lead = re.split(context, focus, maxsplit=1, flags=re.I)[0]
    topic_text = lead if any(re.search(intent,lead,re.I) for intent,_ in TOPICS) else focus
    topics = [evidence for intent, evidence in TOPICS if re.search(intent, topic_text, re.I)]
    if topics:
        lines = [line for line in lines if all(re.search(topic, line, re.I) for topic in topics)]
    matches = []
    for line in lines:
        score = len(words.intersection(re.findall(r"[\w+#-]{3,}", line.casefold())))
        if topics or score >= 2:
            matches.append((score, line))
    if not matches:
        return ""
    best = max(matches, key=lambda pair: pair[0])[1]
    return best if len(best) <= 650 else best[:647] + "…"
