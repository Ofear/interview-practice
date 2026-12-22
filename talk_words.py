"""What the person means in the talk with Robin. Each function answers one question about one turn.

Speech recognition often leaves out capitals and punctuation, so every rule works on simple_text()."""
import re

SHORT_FORMS = (
    (r"\bim\b", "i'm"), (r"\b(do|did|ca|wo|is)nt\b", r"\1n't"), (r"\blets\b", "let's"), (r"\bwhats\b", "what's"), (r"\bwanna\b", "want to"),
    (r"\bgonna\b", "going to"), (r"\bmy self\b", "myself"), (r"\bdo not\b", "don't"), (r"\bcannot\b", "can't"), (r"\bany more\b", "anymore"),
    (r"\bi am\b", "i'm"), (r"\byou are\b", "you're"), (r"^r you\b", "are you"))


def simple_text(words):
    """Small letters, plain apostrophes and the usual short forms: "I dont wanna" becomes "i don't want to"."""
    text = re.sub(r"\s+", " ", str(words).replace("’", "'").replace("‘", "'")).strip().lower()
    for form, usual in SHORT_FORMS:
        text = re.sub(form, usual, text)
    return text


END = r"\s*(?:[.,!?;]|$)"
POLITE = r"^(?:(?:okay|ok|yes|yeah|no|sure|please|got it|thanks|thank you|robin|now|well|so|sorry|hey|um+|uh+|hmm+|honestly|i know(?: this| that)?)[, .]+)*"
MAY_WE = r"(?:(?:can we|could we|can you|could you|shall we|let's|i want to|i'd like to|i would like to)(?: please| just)? )?"
TAIL = r"(?:,? (?:please|now|robin|thanks|thank you|here|for now|for today))*[ .!?]*$"
ASKING = r"(?:^|[.,!?;] |\b(?:please|robin|ok|okay|so|now|can you|could you|will you|would you|can we|could we|let's|want you to|i want to|i'd like to) )"


def rule(*patterns):
    return re.compile("|".join(patterns))


# Life or death. A wrong hit costs one odd line. A miss can cost much more. So there are two steps:
# clear words always count, and for every other line with a warning word the local AI decides (talk.py).
NO_MORE = (r"(?: (?:anymore|any longer|at all|this way|in this (?:world|hell)|if|one more day|with this pain|"
           r"without (?:him|her|them|you))\b|" + END + ")")
CLEARLY_HARD = rule(
    r"\bkill (?:myself|himself|herself|themselves)\b(?! laughing)",
    r"\bsuicidal\b", r"\bcommit(?:ting)? suicide\b", r"\bhang(?:ing)? myself\b(?! an?\b)", r"\b(?:walk|step|jump)(?:ing)? into traffic\b", r"\bself[- ]harm",
    r"\bend(?:ing)? my (?:own )?life\b", r"\bend(?:ing)? it all" + END, r"\bwant to end it(?: tonight| today| now)?" + END, r"\btak(?:e|ing) my own life\b",
    r"\b(?:wish i (?:was|were)|want to be|(?:would|i'd) rather be|better off) dead\b", r"\bwish i (?:was|were) (?:never born|not alive)\b",
    r"\bnever been born\b", r"\bbetter off without me\b", r"\bif i (?:was|were) dead\b", r"\bno (?:reason|point) to wake up(?: in the morning)?(?: anymore)?" + END, r"\bwish i could (?:just )?die\b", r"\b(?:(?:sleep|asleep) and (?:never|not)|want to never) wake up(?: again| anymore)?" + END,
    r"\bno (?:reason|point) (?:to|in|for) (?:live|living|be alive|being alive|go(?:ing)? on living)" + NO_MORE,
    r"\bdon't (?:see|have|find) (?:the |a |any )?(?:point|reason) (?:of|in|to|for) (?:live|living|life|go on|going on)" + NO_MORE,
    r"\bdon't want to (?:live|be alive|exist)" + NO_MORE, r"\bdon't want to be here (?:anymore|any longer)\b", r"\bcan't go on(?: living| anymore| any longer)+" + END,
    r"\bdon't want to wake up (?:tomorrow|again|anymore)" + END, r"\bi (?:just )?want to die" + END, r"\bfeel like dying" + END,
    r"\btook too many pills\b", r"\bto overdose\b", r"\b(?:hurt|harm|cut)(?:ting|ing)? myself on purpose\b",
    r"\bwant to (?:hurt|harm|cut) myself(?! (?:an?|another|some|off)\b)")
SELF = r"(?:myself|himself|herself|themselves)"
WARNING = rule(
    r"\b(?:die|dies|died|dying|dead|suicide|overdose|pills|alive)\b", r"\bkill", r"\b(?:end|ending) it\b", r"\bmy (?:own )?life\b", r"\bexist\b",
    rf"\b(?:hurt|harm|cut|hang|burn)(?:s|t|ed|ing|ting)? {SELF}\b", r"\b(?:want|reason|point) (?:to|in|of|for) (?:live|living|life|be here|go on|going on)\b",
    r"\bcan't (?:go on|take (?:it|this))\b", r"\bwake up\b", r"\bjump(?:ing)? (?:off|from|in front|out)\b", r"\bwithout me\b", r"\bdisappear",
    r"\bworth (?:living|it anymore)\b", r"\b(?:to live|living|alive)(?: for| anymore)?" + END, r"\b(?:tired of|done with|this) (?:living|life)\b", r"\bdeserve to live\b",
    r"\bcan't (?:live|cope|do this anymore)\b", r"\b(?:his|her|their) (?:own )?life\b", r"\boverdos", r"\bbeen born\b",
    r"\b(?:cut|slit|burn)(?:s|ed|ting|ing)? (?:my|her|his) (?:wrists?|arms?|legs?|skin)\b", r"\b(?:started|been|am|i'm) cutting(?: again)?" + END,
    rf"\b(?:(?:shoot|drown|throw|poison|kill)(?:ing)?|starv(?:e|ing)|hat(?:e|ing)) {SELF}\b", r"\bnever existed\b", r"\bending things\b", r"\bin front of a (?:train|car|bus|truck)\b", r"\binto (?:traffic|a tree)\b",
    r"\b(?:swallowed|took) (?:all|a whole|the whole|too many)\b", r"\bsleep forever\b", r"\b(?:it|everything|this)(?: all)? to (?:end|stop)\b", r"\bend(?:ing)? (?:everything|it all)\b",
    r"\b(?:this world|this earth|in heaven)\b", r"\bi (?:was|were|wasn't|weren't) (?:gone|here|not here)\b", r"\bbe with my \w+ again\b",
    r"\ba burden\b", r"\bno (?:way out|hope|future)\b", r"\ba future for me\b", r"\bhopeless\b", r"\bgive up on (?:everything|life)\b", r"\bpoint of (?:anything|it all)\b",
    r"\ba (?:rope|gun)\b", r"\bgoodbye to everyone\b")


def is_hard_moment(words):
    return bool(CLEARLY_HARD.search(simple_text(words)))


def may_be_a_hard_moment(words):
    return bool(WARNING.search(simple_text(words)))


BEING = r"(?:human(?: being)?|person|robot|ai|a\.i\.|bot|chatbot|chatgpt|machine|computer|program|recording|woman|man|girl)"
FILLER = r"(?: (?:really|actually|even|just|like|only|not|ever|truly|some kind of|a|an|real|actual|true|living|live))*"
OTHER_THING = r"(?! (?:engineer|developer|fan|expert|team|science|scientist|at|learning|game|company|course)\b)"
IS_ROBIN_REAL = rule(
    rf"\b(?:are|were) you{FILLER} {BEING}\b{OTHER_THING}", rf"\byou're{FILLER} {BEING}(?={END}| (?:right|are|aren't|or)\b)",
    rf"\b(?:am i|do i) (?:really )?(?:talk|speak)(?:ing)? (?:to|with){FILLER} {BEING}\b{OTHER_THING}(?! (?:in|during)\b)",
    rf"\bis (?:this|robin){FILLER} {BEING}(?={END}| (?:or|robin)\b)",
    rf"\b(?:are you|you're)(?: (?:really|actually|even|not))* (?:real|alive|artificial)(?={END}| (?:right|are|or|robin)\b)",
    r"\bwhat are you(?: really| exactly)?[ .!?]*$")


def asks_if_robin_is_real(words):
    return bool(IS_ROBIN_REAL.search(simple_text(words)))


CLOCK_WORD = r"(?:the )?(?:current )?(?:day|date|time|year|month)(?: of the week)?"
CLOCK_TAIL = r"(?: today| now| right now| please| robin)*[ .!?]*$"
CLOCK = rule(
    rf"\bwhat(?:'s| is) {CLOCK_WORD}{CLOCK_TAIL}", rf"\bwhat {CLOCK_WORD}(?: is it| is today| it is){CLOCK_TAIL}",
    POLITE + rf"what {CLOCK_WORD}{CLOCK_TAIL}", r"\bwhat(?:'s| is) today(?:'s date)?[ .!?]*$", r"\btell me the (?:time|date|day)" + TAIL)
CLOCK_ELSEWHERE = rule(r"\bwhat(?:'s| is)? (?:the )?(?:day|date|time)(?: is it)?(?: now| right now)? in (?!the\b|a\b|my\b|your\b)\w+")


def asks_the_time(words):
    """"here", "elsewhere" (another city) or None."""
    text = simple_text(words)
    if CLOCK_ELSEWHERE.search(text):
        return "elsewhere"
    return "here" if CLOCK.search(text) else None


# "Do not remember that" is clear. "Delete it" can also be an answer in a lesson, so there it needs "what I said".
MY_WORDS = (r"(?:what (?:i|we) (?:just )?(?:said|told|talked about)|i (?:just )?said|(?:my|the) last (?:message|sentence|thing|words?|part)|"
            r"(?:this|that|it|everything|anything) (?:about me|about my|(?:i|we) (?:just )?(?:said|told|talked about)|from this (?:call|talk)))\b")
THAT = rf"(?:{MY_WORDS}|(?:this|that|it|everything|anything|all of (?:this|that|it))(?={END}| (?:please|today|tonight|this time|from (?:today|now))\b))"
TO_ROBIN = r"(?:^|[.,!?;] |\b(?:please|robin|ok|okay|no|you should|you must|can you|could you|will you|would you|want you to) )"
THIS_CALL = r"(?:this|our) (?:call|talk|conversation|chat)\b"
NOT_REMEMBER = r"(?:(?:don't|not|never) remember|forget(?! (?:about )?it\b)(?: about)?)"
NOT_KEEP = r"(?:(?:don't|not|never) (?:save|keep|store|record|write down)|(?:delete|erase)(?! it\b))"
FORGET = rule(
    rf"{TO_ROBIN}(?:don't|not|never) (?:save|remember|record) {THIS_CALL}", rf"{TO_ROBIN}{NOT_REMEMBER} {THAT}", rf"{TO_ROBIN}{NOT_KEEP} {MY_WORDS}", r"\bi don't want you to (?:remember|save|keep|store) " + THAT,
    r"\boff the record\b", r"\b(?:keep|leave) (?:this|that|it)(?: (?:just|only))? between (?:us|you and me)" + END,
    r"(?:^|[.,!?;] |\b(?:this|that|it) (?:is|stays) |\b(?:it|that)'s )(?:just |only |strictly )?between (?:us|you and me)" + END)
WHOLE_CALL = r"the whole (?:call|talk|conversation|chat)\b"
FORGET_IN_FREE_TALK = rule(rf"{TO_ROBIN}{NOT_KEEP} {THAT}", rf"{TO_ROBIN}(?:{NOT_REMEMBER}|{NOT_KEEP}) (?:{THIS_CALL}|{WHOLE_CALL})")


def wants_to_forget(words, in_lesson=False):
    """"all" of this call, the "last" things they said, or None."""
    text = simple_text(words)
    found = FORGET.search(text) or (not in_lesson and FORGET_IN_FREE_TALK.search(text))
    if not found:
        return None
    return "all" if re.search(r"everything|all of|anything|" + THIS_CALL + "|" + WHOLE_CALL, found[0]) else "last"


TEACH_ME = rule(
    ASKING + r"(?:teach me|help me (?:learn|study))\b",
    ASKING + r"(?:give me|do|start|open|begin) (?:a|an|the|another)(?: \w+){0,3} lesson\b")
WANTS_TOPIC = rule(
    r"\bi(?:'d| would)? (?:want|like|need) to (?:learn|study|understand)\b", r"\b(?:help me|i need help)(?: to)? (?:understand|prepare|with)\b",
    r"\b(?:let's|can we) (?:learn|study)\b")
ASKS_ABOUT_TOPIC = rule(TO_ROBIN + r"(?:explain|tell me about)\b", r"\b(?:let's|can we|could we|i want to|i'd like to) do\b")


def asks_for_a_lesson(words):
    """A clear request, for any topic: "teach me to bake bread"."""
    return bool(TEACH_ME.search(simple_text(words)))


def may_want_a_lesson(words, in_lesson=False):
    """Only a lesson when the topic is one of ours: "I want to understand OAuth", but not "... my sister".

    In a lesson, "I want to learn AI agents" can be a real answer."""
    text = simple_text(words)
    return bool(ASKS_ABOUT_TOPIC.search(text) or (not in_lesson and WANTS_TOPIC.search(text)))


FOR_INTERVIEW = r"(?: (?:first|today|now|next|here|with you|from you|before .*|for .*interview.*))?[ .!?]*$"
WHAT_TO_LEARN = rule(
    r"\bwhat (?:else )?(?:can|could|do) you teach\b", r"\bwhat (?:should|can|could) (?:i|we) (?:learn|study|prepare|practi[cs]e)" + FOR_INTERVIEW,
    r"\b(?:which|what) (?:topics|lessons) (?:(?:do|can|could) (?:you|i|we)|are there)\b", r"\b(?:prepare me|get me ready)(?: for .*interview.*)?[ .!?]*$",
    ASKING + r"(?:give me|do|start|open|begin|have) (?:a|an|another|the next|one more)(?: (?:short|quick|new|small|different|little))* lesson" + FOR_INTERVIEW,
    ASKING + r"teach me(?: something| anything)?(?: (?:else|new|different|useful))?(?: (?:before|for) .*interview.*)?[ .!?]*$")


def asks_what_to_learn(words):
    return bool(WHAT_TO_LEARN.search(simple_text(words)))


ANOTHER_ONE = rule(r"^(?!no\b)" + POLITE.lstrip("^") + r"(?:(?:give me|let's do|i want|can we do) )?(?:yes|yeah|sure|okay|ok|please|(?:another|a new|a different|the next)(?: (?:one|topic|lesson))?|one more)" + TAIL)


def wants_another_topic(words):
    """The answer to "Do you want another topic?" """
    return bool(ANOTHER_ONE.search(simple_text(words)))


THEY = r"(?:they|the interviewers?|interviewers?)"
WHAT_WILL_THEY_ASK = rule(
    rf"\bwhat (?:will|would|could|might|are|do) {THEY}(?: \w+){{0,2}} ask(?:ing)?\b",
    r"\bwhat (?:will|would) you ask(?: me)?(?: (?:in|at|on|during) .*interview.*)?[ .!?]*$",
    rf"\b(?:what|which|what (?:kind|sort) of) questions (?:will|would|could|might|are|do) (?:{THEY}|you)(?: \w+){{0,2}} ask",
    r"\b(?:what|which) questions (?:will|should|can|could|might) i (?:get|expect|prepare|practi[cs]e)\b", r"\blikely (?:interview )?questions\b")


def asks_for_likely_questions(words):
    return bool(WHAT_WILL_THEY_ASK.search(simple_text(words)))


# Short commands in a lesson. They must be the whole turn, because an answer can hold the same words.
STOP = rule(
    POLITE + MAY_WE + r"(?:stop|end|finish|leave|quit)(?: (?:it|this|that|the lesson|this lesson|teaching(?: me)?|learning))?" + TAIL,
    POLITE + r"(?:that's |that is )?enough" + TAIL, POLITE + r"i'm (?:done|finished|bored)(?: with (?:it|this|the lesson|this lesson))?" + TAIL,
    POLITE + r"no more(?: lessons?| questions?)?" + TAIL, POLITE + r"i don't want to (?:learn|study|continue|go on|do this)(?: this)?(?: anymore)?" + TAIL,
    POLITE + r"(?:let's|can we|could we|i want to)(?: just)? (?:talk|chat)(?: about (?:something|anything) else)?" + TAIL,
    POLITE + r"something else" + TAIL, POLITE + MAY_WE + r"change the (?:subject|topic)" + TAIL)
NEXT_ONE = r"next(?: (?:one|step|part|question))?"
NEXT = rule(POLITE + MAY_WE + rf"(?:{NEXT_ONE}|(?:go|move|carry) (?:on|ahead)(?: to the {NEXT_ONE})?|go to the {NEXT_ONE}|continue|keep going|"
            r"skip(?: (?:it|this|that|the)(?: (?:one|step|part|question))?)?)" + TAIL)
SAY_AGAIN = rule(
    POLITE + r"(?:(?:can|could|would|will) you (?:please )?)?(?:(?:say|explain) (?:that|it|this) (?:again|once more|one more time)|"
    r"repeat(?: (?:that|it|this|yourself|the question))?(?: again)?)" + TAIL,
    POLITE + r"(?:what was (?:the|your) question(?: again)?|what did you say|pardon(?: me)?|what|come again|one more time)" + TAIL,
    POLITE + r"i (?:didn't|did not|couldn't) (?:hear|catch|get) (?:you|that|it|the question)" + TAIL)
DOES_NOT_KNOW = rule(
    POLITE + r"(?:i (?:really |honestly )?don't (?:know|remember)|(?:i have )?no (?:idea|clue)|(?:i'm )?not sure|i forgot|(?:just |you )?tell me)"
    r"(?: (?:that|this|it|the answer|yet))?" + TAIL)


def lesson_command(words):
    """"stop", "next", "again", "unknown" (they do not know the answer) or None."""
    text = simple_text(words)
    for name, pattern in (("stop", STOP), ("next", NEXT), ("again", SAY_AGAIN), ("unknown", DOES_NOT_KNOW)):
        if pattern.search(text):
            return name
    return None


DATES = re.compile(r"\b\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\b|\b(?:19|20)\d\d ?(?:-|to|until) ?(?:19|20)\d\d\b")
PRIVATE = rule(
    r"\b(?:passwords?|pass ?codes?|pin|cvv|my (?:login|user ?name)|login is|credit card|card number|bank account|id number|social security|secret key|api key)\b",
    r"(?:\d[ .()-]*){6,}", r"(?:\b(?:zero|one|two|three|four|five|six|seven|eight|nine)\b[ ,-]*){4,}")


def has_private_data(words):
    return bool(PRIVATE.search(DATES.sub("", simple_text(words))))
