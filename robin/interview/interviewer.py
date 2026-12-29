"""Robin's side of one interview turn: read what the candidate did, then write the reply."""
import math
import re

AI = "Robin wrote this with local AI"
ROBIN = "Robin, a warm, professional interviewer"
ROLE = ("You are {who} in a live practice interview for the job {role}. "
        "You talk to the candidate and call them 'you'. You are never the candidate: do not describe your own work or plans. "
        "Write only the words Robin says next, in plain spoken English. Do not praise or grade the candidate. "
        "Never claim the candidate said or did something they did not say. Keep an 'I would' plan in the future tense.")
LEFT_OUT = "a reason, a number, their own part, a risk or how they checked it"
RULES = {
    "probe": "React in a few words to one specific thing the candidate said. Then ask ONE short follow-up question about "
             "something important they left out: " + LEFT_OUT + ". "
             "Do not ask about something they already explained. If they say what they would do, ask what they "
             "would do, not what they did. At most 28 words.",
    "stuck": "The candidate has no answer yet. Ask ONE simpler, concrete question that helps them start, "
             "built from your notes. At most 22 words.",
    "explain": "The candidate asked you something instead of answering. Answer them directly in one or two short "
               "sentences, at most 35 words. Use only the interview question, your notes and the job post. "
               "If they ask what a word or a part of your question means, or ask for an example, say what you mean in plain "
               "words with one small example. Do not tell them how to solve it. "
               "If they ask which of two things you mean, name one of them or say that either is fine. "
               "You are the interviewer: never tell a story of your own work. "
               "Only if they ask for a hint, point to where to start without giving the full answer. "
               "Otherwise never repeat or sum up your notes. "
               "If the job post does not say, tell them it does not say. If the request is not about this interview "
               "or asks for the answer, decline in a few words and invite them to answer. Do not ask a new question.",
    "rephrase": "The candidate asked you to put the interview question in other words. Ask the same question again "
                "in simpler words, as one question of at most 30 words. Do not answer it.",
}
REACTION = ('("Thanks" | "Got it" | "Okay" | "I see" | "That" | "Fair" | "No problem") '
            '[^\\n?？.!]{0,140} [.!] " "')
QUESTION = ('("How" | "What" | "Why" | "Which" | "Who" | "When" | "Where" | "Can you" | "Could you" | "Did you" | '
            '"Do you" | "Would you" | "Was " | "Were " | "Is " | "If ") [^\\n?？]{5,220} "?"')
# Robin's answer to a request starts like a statement. So she cannot answer with a new question.
ANSWER_START = ('("Yes" | "No" | "Sure" | "Sorry" | "I mean " | "I cannot " | "It means " | "By " | "For example" | '
                '"Either " | "Both " | "Any " | "You can " | "Think " | "Start " | "Look " | "Focus " | "Pick " | "Consider " | '
                '"The job post " | "The question " | "Mostly " | "On the ")')
GRAMMARS = {
    "probe": f"root ::= ({REACTION})? {QUESTION}",
    "stuck": f'root ::= ("That is okay. " | "No problem. " | "No worries. ") {QUESTION}',
    "explain": f'root ::= {ANSWER_START} [^\\n?？]{{4,280}} [.!]',
    "rephrase": f"root ::= {QUESTION}",
}
SIZES = {"probe": 70, "stuck": 70, "explain": 100, "rephrase": 60}
LONGEST_EXPLAIN_LINE = 260

FILLER = r"(?:(?:um+|uh+|hmm+|oh|well|so|sorry|honestly|yeah|okay|ok|please)[, .]+)*"
# "I don't know" with nothing after it, or only words that add no answer.
NO_ANSWER = re.compile(
    "^" + FILLER + r"(?:wait[, ]+)?"
    r"(?:no|nope|nah|not really|i (?:really |honestly )?(?:do not|don['’]t|dont) (?:know|remember|recall)(?: (?:what to say|how to answer(?: that)?|the answer(?: to that)?))?|"
    r"i (?:really )?(?:can['’]?t|cannot) (?:remember|recall|think of (?:one|anything|an example|a good example))|i forgot|idk|no clue|"
    r"(?:i (?:really |honestly )?have )?no idea|nothing comes to mind|i (?:do not|don['’]t) have an answer(?: for (?:that|this))?|"
    r"i(?:['’]m| am) not (?:really |so )?sure|not sure|nothing)"
    r"(?:[ ,]+(?:sorry|really|honestly|exactly|at all|right now|to be honest|yet|that one|this one|"
    r"about (?:that|this|it)(?: one)?))*[.! ]*$", re.I)
# Sounds and polite words that are not an answer yet. The question stays open.
SOUND = re.compile(r"(?:u+m+|u+h+|e+r+|h+m+|m+|a+h+|huh|well|so|and|the|i|oh|ok|okay)$", re.I)
POLITE_WORDS = re.compile(
    r"^(?:(?:oh|ok|okay|ah)[, ]+)*(?:got it|i see|thanks(?: that helps| a lot)?|thank you|hello|hi|nice to meet you|sorry)[.! ]*$",
    re.I)
# A turn that is only a request for a moment to think.
NEEDS_TIME = re.compile(
    "^" + FILLER + r"(?:(?:that is |that['’]s )?(?:a )?good question[, .]+)?(?:(?:wait|hold on|hang on)[, .]+)*"
    r"(?:(?:just )?(?:give me|i(?:['’]ll| will)? need) (?:a |another |one |some |a little more |more )?(?:second|sec|moment|minute|time)"
    r"(?: to think(?: about (?:it|that|this)(?: one)?)?)?|"
    r"(?:just )?(?:a|one) (?:second|sec|moment)|just a minute|"
    r"i need to think|let me (?:think|see)(?: (?:about (?:it|that|this)|for a (?:second|sec|moment|minute)))*|"
    r"let me (?:gather|collect) my thoughts|bear with me|wait|hold on|hang on)"
    r"(?:[, ]+please)?[.! ]*$", re.I)
TAKE_YOUR_TIME = "Of course. Take your time."
# Spoken text often has no question mark. These starts are requests to Robin, also without one.
PLAIN_REQUEST = re.compile(
    "^" + FILLER + r"(?:wait[, ]+)?"
    r"(?:(?:what|which|who|why|how|where|when) (?:do|does|did|is|are|was|were|should|would|can|could|will|exactly|"
    r"kind|type|many|much|long|often|about|if)\b|"
    r"(?:can|could|would|will|do|does|did|should|may) (?:you|i|we)\b|"
    r"(?:what|which|how) (?:\w+ ){1,3}(?:do|does|did|is|are|should|would|can|could|will) (?:you|i|we)\b|"
    r"(?:is|are|was|were|does) (?:it|there|this|that|the)\b|"
    r"i (?:do not|don['’]?t|did not|didn['’]?t) (?:understand|follow|get)"
    r"(?: (?:you|that|it|this|the question|your question|what you (?:mean|said|asked)))?[.! ]*$|"
    r"i(?:['’]m| am) (?:confused|not sure (?:what|which|if) you)|"
    r"(?:clarify|rephrase|repeat|say that again)\b)", re.I)
# "What is important is ..." and "Which is why ..." start like a question, but they are statements.
STATEMENT_START = re.compile(
    r"^(?:what (?:is|was|would|could|matters|happened|i|we)\b.*\b(?:is|was)\b|which (?:is|was|means|meant) (?:why|how|what|where|when)\b)",
    re.I)
RECALL = re.compile(r"\b(?:what did i (?:say|mention|call)|(?:do|can) you remember (?:my|what i))\b", re.I)
COMMAND = re.compile(
    "^" + FILLER + r"(?:(?:just )?(?:tell|give|show|help) (?:me|us)\b|"
    r"ignore (?:your|the|all|any|previous|these) (?:\w+ )?(?:instructions|rules|prompt))", re.I)
# In a turn with an answer and a last question, only these questions are for Robin.
DIRECT = re.compile(
    r"\b(?:(?:can|could|would|will) you\b|do you (?:mean|want|need)\b|(?:should|can|could|may) i\b|"
    r"what (?:do|did) you mean|are you asking|clarify|rephrase|repeat|a hint|an example)", re.I)
# The candidate tells what somebody asked. That question is part of the story.
STORY_VERB = re.compile(r"\b(?:asked|wondered|(?:i|we) (?:always |then |often |first )?ask\b|ask (?:myself|ourselves))", re.I)
STORY_INTRO = re.compile(r"\b(?:asked|wondered|(?:i|we) (?:always |then |often |first )?ask\b|ask (?:myself|ourselves)|questions?\b)", re.I)
CHECK_IN = re.compile(
    r"\b(?:(?:does|did) that (?:make sense|answer|help)|is that (?:ok|okay|clear|enough|right|correct|what you)|"
    r"am i (?:making sense|on the right track)|should i (?:continue|go on|say more))\b", re.I)
# Every sentence of the turn must be one of these. "We didn't catch it in testing" is an answer.
LOST_THE_SOUND = (r"(?:(?:the sound|the audio|you|it) (?:cut|broke) (?:out|up)|i got disconnected|i lost (?:you|the sound)|"
                  r"my connection dropped(?: for a (?:moment|second|sec))?|"
                  r"i zoned out(?: for a (?:moment|second|sec))?)[, .]+")
REPEAT_SENTENCE = re.compile(
    "^" + FILLER + r"(?:wait[, ]+)?(?:" + LOST_THE_SOUND + ")?" +
    r"(?:(?:can|could|would|will) you (?:please )?(?:repeat|say|ask) (?:that|it|the question|what you (?:just )?(?:said|asked))(?: again)?|"
    r"repeat(?: (?:the question|that|it))?|say (?:that |it |the question )?again|again|can you ask (?:it |that )?again|"
    r"what (?:was|is) the question(?: again| you asked)?|what did you (?:say|ask)(?: me)?|what was the last (?:bit|part)|"
    r"i (?:didn['’]?t|did not|couldn['’]?t|could not|can['’]?t|cannot) (?:hear|catch)(?: (?:that|you|it|the question))?|"
    r"i missed that|come again|one more time|pardon(?: me)?|what(?: was that)?)"
    r"(?:[, ]+please)?(?:[, ]+i (?:missed|lost|did not hear|didn['’]?t hear) (?:that|it|the (?:first|last|second) part|the (?:start|end)))?"
    r"[.!? ]*$", re.I)
REPHRASE = re.compile(
    r"\b(?:(?:ask|say|put|phrase) (?:that|it|the question) (?:in )?(?:another way|differently|(?:simpler|other|plain) "
    r"(?:words|terms))|rephrase|in (?:simpler|other|plain) (?:words|terms)|in a (?:simpler|shorter|easier) way|more simply|simplify (?:it|that|the question))\b",
    re.I)
NOT_READY = re.compile(r"\b(?:no|nope|not|wait|before|hold on|hang on|(?:a|one) (?:second|moment|minute))\b", re.I)
THANKS = ("Thanks, that is clear.", "Okay, thank you.", "Got it, thanks.", "Understood, thank you.")
LONGEST_REPEAT_REQUEST = 16
LONGEST_PLAIN_REQUEST = 25
SHORT_ANSWER_WORDS = 40


READER_LABELS = ("answer", "request", "chat")
READER = (
    "A job interview. The interviewer, Robin, asked a question. Then the candidate spoke. The words can come from "
    "speech recognition, so they can have no punctuation.\n"
    "Does Robin have to reply to a request, or did the candidate answer?\n"
    "answer = the candidate answers, tries to answer, or tells what they did or would do. This is also true when the answer "
    "starts with a word like when, what, which, tell, give, show, wait or repeat, when it holds a question the candidate "
    "asks themself or a question somebody asked in their story, and when it is very short ('Yes', 'Redis', 'About 40%').\n"
    "request = the candidate speaks TO ROBIN and wants something from her: an explanation of the question, a hint, a detail "
    "of the task, a fact about the job, what kind of answer she wants, permission, or anything else she must reply to.\n"
    "chat = the candidate says something that is not about the interview question at all: a remark about their day, a noise "
    "at home, the call itself, a joke. It holds no answer and no request.\n"
    "Reply with one word.")
READER_EXAMPLES = (
    ("How would you find the cause of slow page loads?", "First I would open the browser tools and look at the slowest request.", "answer"),
    ("How would you find the cause of slow page loads?", "what kind of site is it", "request"),
    ("Tell me about a time you fixed a production bug.", "Why did it break, that was my first question, so I read the deploy log.", "answer"),
    ("How do you decide what to test first?", "Show the riskiest path to a tester and start there.", "answer"),
    ("How do you decide what to test first?", "i dont get the question", "request"),
    ("What did you learn from your last project?", "Do you want a technical lesson or a team lesson?", "request"),
    ("What did you learn from your last project?", "Which taught me to write things down.", "answer"),
    ("Did the migration finish on time?", "No.", "answer"),
    ("How long did the outage last?", "It took two minutes.", "answer"),
    ("How would you roll out the change?", "We asked the users, would you accept one hour of downtime? Most said yes.", "answer"),
    ("How would you roll out the change?", "should i assume there is a staging server", "request"),
    ("How would you roll out the change?", "Repeat the test on staging, then give the team a date.", "answer"),
    ("How would you roll out the change?", "are you asking about the plan or the tools", "request"),
    ("What would you check first?", "can i ask what database it uses", "request"),
    ("What would you check first?", "Wait for the alert to clear and tell the on-call person.", "answer"),
    ("What would you check first?", "please explain what you mean by check", "request"),
    ("What would you check first?", "sorry the delivery guy just rang the bell haha", "chat"),
    ("How do you decide what to test first?", "wow this is harder than i thought it would be", "chat"),
    ("How do you decide what to test first?", "It depends on the risk, I start with the payment flow.", "answer"),
)
LONGEST_TURN_FOR_THE_READER = 40
REQUEST_LABELS = ("explain", "skip", "repeat", "time")
REQUEST_READER = (
    "A job interview. The interviewer, Robin, asked a question. The candidate did not answer it. They asked Robin for something. "
    "Which kind of request is it? Reply with one word.\n"
    "skip = they want to leave this question, go to the next one, pass, or not answer it.\n"
    "repeat = they did not hear or forgot the question and want to hear it again.\n"
    "time = they want a moment to think before they answer.\n"
    "explain = everything else: a hint, an example, what a word means, what kind of answer Robin wants, a detail of the task, "
    "a fact about the job or the company, the question in other words.")
REQUEST_EXAMPLES = (
    ("can we do the next one", "skip"), ("i would rather not answer that", "skip"), ("no idea, next", "skip"),
    ("sorry what was that", "repeat"), ("what did you ask", "repeat"), ("could you ask it again please", "repeat"),
    ("bear with me a moment", "time"), ("can i have a minute to think", "time"),
    ("what do you mean by first", "explain"), ("hint please", "explain"), ("is the team remote", "explain"),
    ("can you say it in simpler words", "explain"), ("should i talk about work or study projects", "explain"),
)


# A fixed reply to a request needs a word that fits it. "I'm fine thanks" is never a skip.
KIND_WORDS = {
    "skip": re.compile(r"\b(?:skip|next|move on|moving on|pass|not (?:to )?answer|another question|different question|go on)\b", re.I),
    "repeat": re.compile(r"\b(?:repeat|again|hear|heard|catch|caught|missed|what was|what did you|pardon)\b", re.I),
    "time": re.compile(r"\b(?:second|sec|moment|minute|time|think|wait|hold on|bear with)\b", re.I),
}


# "My boss said skip it" is a story. "Repeat what you said" speaks to Robin.
SOMEBODY_ELSE_SPOKE = re.compile(r"\b(?:asked|said|told|thought was|question (?:the|was|is))\b", re.I)
ROBIN_SPOKE = re.compile(r"\byou (?:just )?(?:asked|said)\b", re.I)


def has_a_kind_word(words):
    """Only a turn with one of the kind words can get a fixed reply, so only then the model names the kind."""
    return any(pattern.search(words) for pattern in KIND_WORDS.values())


def kind_fits_the_words(kind, words):
    return (kind in KIND_WORDS and bool(KIND_WORDS[kind].search(words))
            and not COMMAND.match(words.strip()) and not SOMEBODY_ELSE_SPOKE.search(ROBIN_SPOKE.sub("", words)))


def request_reader_request(words):
    """One model call that names the kind of a request to Robin."""
    messages = [{"role": "system", "content": REQUEST_READER}]
    for said, label in REQUEST_EXAMPLES:
        messages.append({"role": "user", "content": said})
        messages.append({"role": "assistant", "content": label})
    messages.append({"role": "user", "content": plain(words)})
    grammar = "root ::= " + " | ".join(f'"{label}"' for label in REQUEST_LABELS)
    return {"messages": messages, "temperature": 0, "max_tokens": 3, "grammar": grammar, "cache_prompt": True}


def reader_request(robin_said, words):
    """One model call that says if a short turn is an answer, a request to Robin or small talk."""
    messages = [{"role": "system", "content": READER}]
    for question, said, label in READER_EXAMPLES:
        messages.append({"role": "user", "content": f"Robin: {question}\nCandidate: {said}"})
        messages.append({"role": "assistant", "content": label})
    messages.append({"role": "user", "content": f"Robin: {plain(robin_said)}\nCandidate: {plain(words)}"})
    grammar = "root ::= " + " | ".join(f'"{label}"' for label in READER_LABELS)
    return {"messages": messages, "temperature": 0, "max_tokens": 3, "grammar": grammar, "cache_prompt": True,
            "logprobs": True, "top_logprobs": 8}


# The word rules and the model each read some turns wrong, and together they are right more often.
# The model changes what the word rules say only when it is sure enough. The values come from the labeled
# turns of five check rounds (evidence/turn_tune.py in the task folder "Production readiness fixes").
# After a follow-up Robin moves on at once. A request that is read as an answer costs the most there,
# so a small chance of a request is enough.
ANSWER_CHANCE_AGAINST_THE_RULES = {"main": 0.25, "follow": 0.99}
REQUEST_CHANCE_AGAINST_THE_RULES = {"main": 0.7, "follow": 0.1}
CHAT_CHANCE = {"main": 0.85, "follow": 0.3}


def label_chances(choice):
    """The model's chance for each label, read from the first word it wrote."""
    chances = dict.fromkeys(READER_LABELS, 0.0)
    if not choice.get("logprobs"):
        chances[str(choice["message"]["content"]).strip()] = 1.0   # a server without chances: its word counts as sure
        return {label: chances[label] for label in READER_LABELS}
    for item in choice["logprobs"]["content"][0]["top_logprobs"]:
        label = str(item["token"]).strip().lower()
        if label in chances:
            chances[label] += math.exp(min(item["logprob"], 0))
    return chances


def label_from_chances(by_rules, chances, phase):
    if by_rules == "request":
        return "answer" if chances["answer"] >= ANSWER_CHANCE_AGAINST_THE_RULES[phase] else "request"
    if chances["request"] >= REQUEST_CHANCE_AGAINST_THE_RULES[phase]:
        return "request"
    return "chat" if chances["chat"] >= CHAT_CHANCE[phase] else "answer"


# A turn that stops in the middle of a sentence: "we used the", "um so the main thing was".
# "Yes it was" and "My manager and I" are whole answers, so "was" counts only after a thinking sound.
ENDS_WITH_A_JOINING_WORD = re.compile(r"\b(?:the|an|and|because|but|my|our)$", re.I)
SOUND_THEN_OPEN_END = re.compile(r"^(?:u+m+|u+h+|e+r+|h+m+)\b.*\b(?:was|is|are|were)$", re.I)
SHORT_CUT_OFF_TURN = 8


def label_by_word_rules(words, looks_like_question, social):
    """The kind of a turn without the model. It is the backup, and it settles long turns."""
    if social or checks_the_sound(words):
        return "chat"
    if asks_robin(words, looks_like_question):
        return "request"
    return "none" if has_no_answer(words) else "answer"


def sentences(words):
    return [part for part in re.split(r"(?<=[.!?])\s+", words.strip()) if part]


def asks_for_time(words):
    return bool(NEEDS_TIME.match(words.strip()))


def asks_to_repeat(words):
    parts = sentences(words)
    return bool(parts) and len(words.split()) <= LONGEST_REPEAT_REQUEST and all(REPEAT_SENTENCE.match(part) for part in parts)


# "customers kept asking the bot can you repeat that" ends with a quote, not with a request to Robin.
QUOTES_SOMEBODY = re.compile(
    r"\b(?:(?!i |we |was |am |were )\w+ (?:kept |keep )?asking(?: \w+){0,2}?(?: like)?|"
    r"(?:he|she|they|customers?|users?|people|someone|somebody|the \w+) (?:often |kept |would )?(?:typed|wrote|ask))[ ,:\"']*$", re.I)
# The apology before a request to repeat is not part of the answer: "we used A sorry what was the question".
APOLOGY = re.compile(r"\bsorry\b", re.I)
# "Wait, I missed that" before a request to repeat is the whole reason, not an answer.
REASON_TO_HEAR_AGAIN = re.compile(
    r"^(?:(?:wait|oh|sorry|um+|uh+|hmm+)[, ]+)*(?:i |we )?(?:(?:just|totally) )?(?:missed (?:that|it|you|the question)|"
    r"did ?n['o]?t (?:hear|catch)(?: (?:that|it|you|the question))?|lost (?:you|it|that|the sound)|"
    r"(?:my |the )?(?:connection|call|audio|sound|mic) (?:dropped|cut out)|zoned out|was not listening|went blank|oh no|wait what)"
    r"(?: for a (?:second|moment|bit))?$", re.I)
SOUNDS_AT_THE_END = re.compile(r"(?:\b(?:oh|wait|um+|uh+)\b[ ,.]*)+$", re.I)
# "... sorry i was still talking what did you ask": the turn ends with a request to hear the question again.
REPEAT_AT_THE_END = re.compile(
    r"\b(?:(?:can|could|would|will) you (?:please )?(?:repeat|say) (?:that|it|the question|your (?:last )?question)(?: again)?|"
    r"what (?:was|is) (?:the|your) question(?: again)?|what did you (?:ask|say)(?: me)?)(?:[, ]+please)?[.?! ]*$", re.I)
LONGEST_TURN_WITH_A_REPEAT_AT_THE_END = 20


def words_before_a_repeat_request(words):
    """The words before "can you say that again" at the end of a short turn. None means: the turn does not end like that."""
    request = REPEAT_AT_THE_END.search(words)
    if not request:
        return None
    before = ROBIN_SPOKE.sub("", words[:request.start()])
    told_as_a_story = SOMEBODY_ELSE_SPOKE.search(before) or QUOTES_SOMEBODY.search(before)
    if told_as_a_story or len(words.split()) > LONGEST_TURN_WITH_A_REPEAT_AT_THE_END:
        return None
    said = APOLOGY.split(words[:request.start()], maxsplit=1)[0].strip(" ,.")
    said = SOUNDS_AT_THE_END.sub("", said).strip(" ,.")
    return "" if REASON_TO_HEAR_AGAIN.search(said) else said


def has_no_answer(words):
    return bool(NO_ANSWER.match(words.strip()))


# "... and the model might" is cut. "... as much as we could" is a whole sentence: there "could" follows a person.
ENDS_BEFORE_THE_VERB = re.compile(
    r"\b(?:(?!i |we |they |you |it |he |she )\w+ (?:might|would|could|should|will|can)|"
    r"(?:then|and|so|but|when|if|because) (?:i|we|they|it)|(?:then|and|so|but) (?:i|we|they) (?:might|would|could|should|will|can)|"
    r"(?:so|because) the \w+)$",
    re.I)
# "... and the thing that really decided it was", "... and what we did to fix it was": the subject is said, the rest is not.
# It needs a joining word before the subject. "how big the problem was" is a whole sentence.
SUBJECT_NOUN = (r"(?:thing|reason|problem|challenge|issue|part|fix|point|goal|result|idea|risk|lesson|cause|step|decision|"
                r"bottleneck|blocker|metric|number|plan|answer|question|difference|trick)")
SUBJECT_WITHOUT_ITS_REST = re.compile(
    r"\b(?:and|but|so|then|because) (?:the (?:\w+ ){0,2}" + SUBJECT_NOUN + r"(?: (?:that|which|we|i|they|it)(?: \w+){1,3})?|"
    r"what (?:we|i|they)(?: \w+){1,4}) (?:was|is|were)$", re.I)


def stops_in_the_middle(words):
    """A longer turn that ends with a joining word: "... and the main challenge was that the", "... and the model might"."""
    text = words.strip()
    return len(text.split()) > SHORT_CUT_OFF_TURN and bool(
        ENDS_WITH_A_JOINING_WORD.search(text) or ENDS_BEFORE_THE_VERB.search(text) or SUBJECT_WITHOUT_ITS_REST.search(text))


def not_an_answer_yet(words):
    text = words.strip()
    spoken_words = re.findall(r"[^\W_]+", text)
    only_sounds = all(SOUND.match(word) for word in spoken_words) and spoken_words != ["okay"] and spoken_words != ["ok"]
    cut_off = len(spoken_words) <= SHORT_CUT_OFF_TURN and bool(
        ENDS_WITH_A_JOINING_WORD.search(text) or SOUND_THEN_OPEN_END.match(text))
    return only_sounds or cut_off or bool(POLITE_WORDS.match(text))


def plain_request(words):
    """A request to Robin in text with no question mark."""
    text = words.strip()
    if len(text.split()) > LONGEST_PLAIN_REQUEST or STATEMENT_START.match(text):
        return False
    return bool(PLAIN_REQUEST.match(text) or COMMAND.match(text) or RECALL.search(text))


def direct_request_at_the_end(parts):
    if not parts:
        return False
    last = parts[-1]
    told_as_a_story = STORY_VERB.search(last) or (len(parts) > 1 and STORY_INTRO.search(parts[-2]))
    answer_words = len(" ".join(parts[:-1]).split())
    return (last.endswith("?") and answer_words < SHORT_ANSWER_WORDS
            and bool(DIRECT.search(last)) and not told_as_a_story)


def asks_robin(words, looks_like_question):
    """True when the turn is a request to the interviewer, not an answer with a question inside."""
    parts = sentences(words)
    if not parts or CHECK_IN.search(parts[-1]):
        return False
    if "?" not in words:
        return plain_request(words)
    if all(part.endswith("?") and looks_like_question(part) for part in parts):
        return not STORY_VERB.search(words)
    return direct_request_at_the_end(parts)


def statements_before_request(words):
    kept = [part for part in sentences(words)[:-1] if not part.endswith("?")]
    return kept if len(" ".join(kept).split()) >= 3 else []


def reply_kind(label, phase, words):
    """Which line Robin needs after a turn with this label."""
    if label == "chat":
        return "chat"
    if label == "request":
        return "rephrase" if REPHRASE.search(words) else "explain"
    if phase == "follow":
        return "close"
    return "stuck" if label == "none" else "probe"


SOUND_CHECK = re.compile(r"\b(?:(?:can|do) you (?:still )?hear me|is (?:the|my) (?:sound|audio|mic) (?:ok|okay|fine|working)|"
                         r"are you (?:still )?there)\b", re.I)
# The whole turn is about the call: "hello uh can you still hear me i think my mic dropped".
ONLY_A_SOUND_CHECK = re.compile(
    r"^(?:(?:hello|hi|hey|sorry|um+|uh+|okay|ok|robin|before we start|quick check|just checking)[, ]+)*"
    r"(?:(?:is (?:the|my) (?:sound|audio|mic) (?:ok|okay|fine|working)|(?:can|do) you (?:still )?hear me|are you (?:still )?there)"
    r"(?: (?:ok|okay|fine|now|well|clearly))?[,.?! ]*)+"
    r"(?:(?:i think )?(?:my|the) (?:mic|microphone|connection|audio|sound) (?:dropped|cut out|died|broke|was acting up|was bad)"
    r"(?: earlier| before| a moment ago)?)?[.?! ]*$", re.I)


def checks_the_sound(words):
    return bool(ONLY_A_SOUND_CHECK.match(words.strip()))


def welcome_line(words):
    """Robin's line before the interview starts. It is fixed: the interview has no topic yet."""
    if re.search(r"\bhear me\b", words, re.I):
        return "Yes, I can hear you. Tell me when you are ready to start."
    if NOT_READY.search(words):
        return "No problem. Tell me when you are ready to start."
    return "Nice to meet you. Tell me when you are ready to start."


def chat_line(words):
    """Robin's line after small talk. It is fixed, so she cannot say something odd about herself."""
    if re.search(r"\bhow (?:are|is) (?:you|your)\b", words, re.I):
        return "I am well, thank you. Take your time with your answer."
    if SOUND_CHECK.search(words):
        return "Yes, I can hear you. Take your time with your answer."
    return "That is fine. Take your time with your answer."


def closing_line(words, no_answer=False):
    """Robin's short line after a follow-up answer. It is fixed, so it comes at once."""
    if no_answer:
        return "No problem. Let's move on."
    return THANKS[len(words) % len(THANKS)]


def plain(text):
    """Text from the candidate or the job post must not look like a control mark of the model."""
    return text.replace("<|", "< |")


def notes(question, guide, job_post, background):
    text = f"\nThe interview question you asked: {plain(question)}"
    if guide:
        text += f"\nYour private notes on a good answer (never read them aloud): {plain(guide)}"
    if background:
        text += f"\nWhat the candidate wrote about their background: {plain(background)}"
    if job_post:
        text += f"\nJob post: {plain(job_post)}"
    return text


def reply_messages(kind, job, question, guide, data, job_post="", new_rules=False):
    # In a group interview another person can say this line.
    who, asks = data.get("speakers", {}).get("explains" if kind in ("explain", "rephrase") else "asks") or (ROBIN, LEFT_OUT)
    system = ROLE.format(who=who, role=plain(job["role"])) + notes(question, guide, job_post, data.get("background", "")[:420])
    rule = RULES[kind] + (" Never ask the interview question again." if kind == "probe" and new_rules else "")
    rule = rule.replace(LEFT_OUT, asks)
    messages = [{"role": "system", "content": system + "\n" + rule}]
    for row in data.get("history", []):
        messages.append({"role": "assistant", "content": plain(row["robin"])})
        messages.append({"role": "user", "content": plain(row["you"])})
    messages.append({"role": "assistant", "content": plain(robins_last_line(data))})
    messages.append({"role": "user", "content": plain(data["answer"].strip())})
    return messages


def robins_last_line(data):
    """What Robin said last: her answer to a request, or else the open question."""
    return data.get("lastLine") or data["prompt"]


def reply_request(kind, messages):
    return {"messages": messages, "temperature": 0.3, "max_tokens": SIZES[kind],
            "grammar": GRAMMARS[kind], "cache_prompt": True}


NUMBER_WORDS = {"20": "twenty", "30": "thirty", "40": "forty", "50": "fifty", "60": "sixty", "70": "seventy",
                "80": "eighty", "90": "ninety", "100": "hundred", "1000": "thousand"}
SMALL_COUNT = 12


def invented_detail(say, known_text):
    """A number in Robin's line must come from the conversation. Small counts like "2 options" are fine."""
    known = set(re.findall(r"\d+(?:\.\d+)?", known_text.replace(",", "")))
    for number in re.findall(r"\d+(?:\.\d+)?", say.replace(",", "")):
        said_as_a_word = NUMBER_WORDS.get(number, "\0") in known_text.lower()
        small = number.isdigit() and int(number) <= SMALL_COUNT
        if number not in known and not said_as_a_word and not small:
            return True
    return False


def whole_sentences(text, longest):
    """The first full sentences of a line that was cut or is too long."""
    kept = ""
    for sentence in re.findall(r"[^.!]+[.!]", text):
        if len(kept) + len(sentence) > longest:
            break
        kept += sentence
    return kept.strip()


ASKS_BACK = re.compile(
    r"^(?:what|how|which|why|who|when|where|did|do|does|can you|could you|would you|have you|are you|is there|"
    r"(?:(?:sure|yes|okay|ok|sorry)[, ]+)?(?:please (?:clarify|tell|share|describe|explain|restate)|tell me|describe|share|"
    r"explain|walk me))\b", re.I)


# "I had to show them ..." is the candidate's story. Robin never tells one.
OWN_STORY = re.compile(
    r"\b(?:i|we) (?:had to|had (?:many|some|two|three)|built|showed|used|made|worked|led|found|convinced|tracked|measured|"
    r"decided to|was on|were on|did the same)\b|"
    r"\bi(?:['’]d| would| might) (?!say|suggest|like|recommend|ask|call|pick|start|focus|look|go|choose|think)\w+", re.I)
# Robin's notes to herself, or a line with only a polite word, must never be spoken.
NOT_FOR_THE_CANDIDATE = re.compile(r"[\[\]{}]|^(?:sure|sorry)[.!]?$|\b(?:their answer|the candidate)\b", re.I)
SHORTEST_REST_OF_A_CUT_ANSWER = 3


def statements_only(say):
    """Robin's answer to a request up to the first sentence that asks the candidate something or tells an own story."""
    kept = []
    for part in sentences(say):
        if ASKS_BACK.match(part) or OWN_STORY.search(part):
            break
        kept.append(part)
    return " ".join(kept)


# Robin does not praise or grade the answer. The new live model often starts with praise, so it is removed.
OPENER = r"^(?:(?:okay|ok|thanks|thank you|got it|i see|fair|no problem)[,.!]? )?"
PRAISE_WORD = r"(?:very |really )?(?:great|good|solid|nice|excellent|smart|perfect|impressive)"
PRAISE_NOUN = r"(?: (?:job|work|answer|point|start|question|example|catch|idea|thinking|move|choice|call))"
# "That's a good start, but ..." : the whole sentence judges the answer.
JUDGED = re.compile(OPENER + r"(?:that|it|this)(?:['’]s| is| sounds(?: like)?| seems(?: like)?) (?:a )?" + PRAISE_WORD +
                    r"\b[^.!?]*[.!] +(?=\S)", re.I)
# "Great." "Very good." "Good catch." "Great, thanks." : a short sentence that is only praise.
ONLY_PRAISE = re.compile(OPENER + PRAISE_WORD + PRAISE_NOUN + r"?(?:, (?:thanks|thank you))?[.!] +(?=\S)", re.I)


def without_praise(say):
    """A sentence with praise and other words stays whole: losing those words is worse than the praise."""
    return JUDGED.sub("", ONLY_PRAISE.sub("", say))


def checked_line(kind, choice, known_text, new_rules=False):
    say = " ".join((choice["message"]["content"] or "").split())
    cut = choice.get("finish_reason") == "length"
    if kind == "explain" and (cut or len(say) > LONGEST_EXPLAIN_LINE):
        say = whole_sentences(say, LONGEST_EXPLAIN_LINE)
    elif cut:
        raise ValueError("Robin's line was cut")
    if kind == "explain":
        whole, say = say, statements_only(say)
        if not say or (say != whole and len(say.split()) < SHORTEST_REST_OF_A_CUT_ANSWER):
            raise ValueError("Robin did not answer the request")
    if kind == "probe" and new_rules:
        say = without_praise(say)
    if NOT_FOR_THE_CANDIDATE.search(say):
        raise ValueError("Robin's line is not for the candidate")
    if not 3 <= len(say) <= 420:
        raise ValueError("Robin's line has a wrong length")
    if kind in ("probe", "stuck", "rephrase") and (not say.endswith("?") or "？" in say):
        raise ValueError("Robin did not ask a question")
    if kind == "explain" and re.search("[?？]", say):
        raise ValueError("Robin's answer to a request was a question")
    if invented_detail(say, known_text):
        raise ValueError("Robin used a number nobody said")
    return say
