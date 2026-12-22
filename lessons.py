"""Short lessons for the time before an interview. Each lesson has checked notes and a source.

say = what Robin teaches, ask = her small question, key = the checked short answer, line = one sentence for the interview.
"""
import re


def step(say, ask, key, wants_question=False):
    """wants_question: a good answer is itself a question."""
    return {"say": say, "ask": ask, "key": key, "wants_question": wants_question}


LESSONS = (
    {"id": "rag", "title": "RAG", "match": r"\b(?:rag|retrieval[- ]augmented(?: generation)?)\b",
     "source": "https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/rag/rag-solution-design-and-evaluation-guide",
     "steps": (
         step("RAG means retrieval augmented generation. Before the model answers, the app searches your documents and puts the best "
              "pieces into the prompt. So the model can use facts that were not in its training.",
              "Why would a support bot need that?",
              "The bot needs company facts that are private or new, and the model never saw them in training."),
         step("The work has two parts. First you cut documents into small pieces and store them in a search index. "
              "Then, for each question, you find the closest pieces and send them with the question.",
              "What can go wrong if the pieces are too big or too small?",
              "Big pieces bring noise and use up the prompt. Small pieces lose the context around a fact."),
         step("RAG lowers made-up answers, but it does not remove them. If the search finds the wrong page, the answer can be wrong too. "
              "So teams test the search and the answer separately.",
              "If the answer is wrong, what would you check first?",
              "Check if the right piece was found. If not, fix the search. If yes, fix the prompt or the model.")),
     "line": "RAG searches for the right facts first, then the model answers from them, and I test the search and the answer separately."},
    {"id": "embeddings", "title": "embeddings", "match": r"\b(?:embeddings?|vector (?:search|databases?|stores?)|semantic search)\b",
     "source": "https://developers.google.com/machine-learning/crash-course/embeddings/embedding-space",
     "steps": (
         step("An embedding turns a text into a list of numbers. Texts with a similar meaning get lists that are close to each other.",
              "Which two should be close: reset my password, I can't log in, or pizza near me?",
              "Reset my password and I can't log in are close, because they are about the same problem."),
         step("Vector search uses this. You embed the question, then you find the stored texts with the closest numbers. "
              "It finds matches even when the words are different.",
              "When can plain keyword search be better?",
              "Keyword search is better for exact names, codes and numbers, like an error code. Many teams use both together."),
         step("With many vectors, comparing against every one is slow. So vector databases often use an approximate index. "
              "It is much faster, and it can miss a few good matches.",
              "What do you trade for that speed?",
              "You trade a little accuracy. The index can miss some of the true closest matches.")),
     "line": "Embeddings let me search by meaning, and I add keyword search when exact names or codes matter."},
    {"id": "fine-tuning", "title": "fine-tuning", "match": r"\bfine[- ]?tun(?:e|ing|ed)\b",
     "source": "https://learn.microsoft.com/en-us/azure/foundry/fine-tuning/overview",
     "steps": (
         step("Fine-tuning means you train a ready model a bit more on your own examples. It is good for a fixed style, format or a narrow task.",
              "Would you use it to teach the model today's prices?",
              "No. Prices change, so you would train again each time. Put fresh facts in the prompt, for example with RAG."),
         step("A common order is: try a better prompt first, then add retrieval for facts, and fine-tune last. "
              "Fine-tuning needs good examples, training time and new tests.",
              "Why start with the prompt?",
              "It is the cheapest and fastest thing to change, and it is often enough."),
         step("A small way to fine-tune is called LoRA. It trains a few extra weights and keeps the big model as it is. That needs much less memory.",
              "How would you know that the tuned model is really better?",
              "Compare it with the old one on test examples that were not used for training.")),
     "line": "I start with the prompt, add retrieval for facts, and fine-tune only when I need a fixed style or a narrow task."},
    {"id": "evals", "title": "testing AI answers", "match": r"\b(?:evals?|(?:test|testing|evaluat\w+|measur\w+) (?:an? |the )?(?:ai|llms?|models?|prompts?|ai answers|answers))\b",
     "source": "https://platform.claude.com/docs/en/test-and-evaluate/develop-tests",
     "steps": (
         step("An eval is a test for an AI system. You keep a set of real examples and say what a good answer is for each one. "
              "You run the set again after every change.",
              "Why is trying three questions by hand not enough?",
              "A few tries can look good by luck. A bigger fixed set shows if a change broke something else."),
         step("There are three common ways to grade. Code can check exact things, like valid JSON. People can judge hard cases. "
              "Another model can grade many answers fast.",
              "What is the risk when a model grades the answers?",
              "The grader can be wrong too. Compare some of its grades with a person's grades before you trust it."),
         step("Good examples come from real use, and from real failures. Each time a user finds a bad answer, you add it to the set.",
              "Which number would you show to a client?",
              "Show a number they care about, such as how many tickets were solved correctly, next to the old number.", wants_question=True)),
     "line": "I build a small set of real examples first, so every change to the AI has a number and not only a feeling."},
    {"id": "agents", "title": "AI agents", "match": r"\b(?:ai agents?|agents?|agentic|tool (?:use|calling|calls?)|function calling)\b",
     "source": "https://www.anthropic.com/engineering/building-effective-agents",
     "steps": (
         step("An agent is a model that uses tools in a loop. It picks a tool, reads the result, and decides the next step, until the task is done.",
              "What is the difference from a fixed workflow?",
              "In a workflow, the code decides the steps. In an agent, the model decides them."),
         step("The model does not run the tool itself. It only asks for it, with a name and some values. For your own tools, your code checks the request and runs it.",
              "Why is that check important?",
              "The model can ask for something wrong or dangerous. Your code must check the values and the permissions."),
         step("Agents cost more and small mistakes can add up over many steps. So start with the simplest thing that works. "
              "Give the agent clear stop rules, and ask a person before risky actions.",
              "Which action would you never let it do alone?",
              "For example, sending money or deleting data. A person should confirm things that are hard to undo.")),
     "line": "I use a fixed workflow when the steps are known, and an agent only when the steps really change from case to case."},
    {"id": "prompt-injection", "title": "prompt injection", "match": r"\b(?:prompt injections?|jailbreak\w*)\b",
     "source": "https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html",
     "steps": (
         step("Prompt injection means that a text tricks the model into following new instructions. The text can come from the user, "
              "or it can hide in a web page or an email that the model reads.",
              "Why is the hidden kind more dangerous?",
              "The user did nothing wrong and often sees nothing. The attack comes in with normal content."),
         step("You cannot stop it with a better prompt alone. The model reads instructions and data in the same text, so it can mix them up.",
              "So where do you put the real protection?",
              "Put it outside the model: few permissions, checks in the code, and a person who approves risky actions."),
         step("Think about what the model can reach. If it reads outside text, sees private data and can also send things out, "
              "an attacker can steal the data.",
              "Which of those three would you remove first?",
              "Without any one of them, this kind of data theft does not work. Other attacks can still happen. Often the easiest is to block sending data out, or to ask a person first.")),
     "line": "I treat everything the model reads as untrusted, and I limit what it can do instead of hoping the prompt will hold."},
    {"id": "context-window", "title": "tokens and the context window", "match": r"\b(?:tokens?|context (?:window|length|size))\b",
     "source": "https://platform.claude.com/docs/en/build-with-claude/context-windows",
     "steps": (
         step("A model reads tokens, not words. A token is a piece of text: a word, or a part of a word. Price and speed depend on the number of tokens.",
              "Which costs more: a long chat history or a short question?",
              "The long history, because with most APIs the app sends the history again with each new question."),
         step("The context window is the most tokens the model can use at one time. The instructions, the history, the documents and the answer all share it.",
              "What can you do when a chat gets too long?",
              "Keep the last turns, write a short summary of the old ones, and search for old facts only when you need them."),
         step("More text is not always better. A model can miss a detail in the middle of a very long prompt.",
              "So how do you choose what goes in?",
              "Send only what helps this question, and put the important parts where they are easy to find.")),
     "line": "I treat the context window like a small desk: only the papers for this question go on it."},
    {"id": "hallucinations", "title": "AI hallucinations", "match": r"\b(?:hallucinat\w+|made[- ]up answers|grounding)\b",
     "source": "https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations",
     "steps": (
         step("A hallucination is an answer that sounds right but is false. The model writes likely words. By itself, it does not check if they are true.",
              "Why is it hard for a user to notice?",
              "The wrong answer can sound just as sure as a right one."),
         step("Three things help. Give the model the source text. Ask it to show the exact quote it used. And let it say, I don't know.",
              "How does the quote help you?",
              "Your code or the user can check that the quote is really in the source."),
         step("None of this brings the errors to zero. So the plan depends on the risk. For a movie tip, an error is fine. For a medical dose, a person must check.",
              "How would you explain that to a client?",
              "Say what the error rate is, what an error costs, and where a person checks the answer.")),
     "line": "I cannot promise zero errors, so I show the source, measure the error rate, and put a person where a mistake is expensive."},
    {"id": "idempotency", "title": "safe retries", "match": r"\b(?:idempoten\w+|safe retr(?:y|ies)|retry safely|retries|payment recovery)\b",
     "source": "https://docs.stripe.com/api/idempotent_requests",
     "steps": (
         step("Think of a payment request with no reply. Maybe it failed. Maybe it worked and only the reply was lost. You don't know.",
              "What is the danger if you just send it again?",
              "The customer can pay two times."),
         step("Idempotent means that doing it twice has the same effect as doing it once. With payments, you send a unique key with the request. "
              "If the same key comes again, the server returns the first result and does not charge again.",
              "Should a retry use a new key or the same key?",
              "The same key. A new key looks like a new payment."),
         step("Retries also need rest. Wait longer after each failure, and add a small random time. Then a thousand clients do not all come back in the same second.",
              "Which errors should you not retry?",
              "Do not retry a clear no, like wrong card data or a bad request. The same request will fail again.")),
     "line": "When the result is unknown, I soon retry with the same idempotency key, so the retry does not charge the customer again."},
    {"id": "caching", "title": "caching", "match": r"\bcach(?:e|es|ing)\b",
     "source": "https://learn.microsoft.com/en-us/azure/architecture/patterns/cache-aside",
     "steps": (
         step("A cache keeps a copy of data in a faster place. In the common way, the app looks in the cache first. If it is not there, "
              "it reads the database and saves a copy for next time.",
              "Which data is good for a cache?",
              "Data that is read often and changes rarely, like a product page."),
         step("The hard part is old data. You can give each copy a short life, or delete the copy when the data changes. Many teams do both.",
              "What happens if the life is very long?",
              "Users can see old data for a long time."),
         step("A second problem comes when a popular copy ends. Many requests go to the database at the same moment.",
              "How can you protect the database?",
              "Let one request make the new copy while the others wait or use the old one. Random life times help when many copies end at the same time.")),
     "line": "I cache what is read often and changes rarely, and I decide first how old the data may be."},
    {"id": "queues", "title": "message queues", "match": r"\b(?:(?:message |job |task )?queues?|kafka|rabbitmq|background jobs?)\b",
     "source": "https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/welcome.html",
     "steps": (
         step("A queue holds work for later. The web request puts a message in and answers fast. A worker takes the message and does the slow part.",
              "Give me one task that fits a queue.",
              "For example, sending an email or making a report. The user does not have to wait for it."),
         step("Many queues promise to deliver at least once. So the same message can come two times.",
              "What must the worker do about that?",
              "The work must be safe to do twice. For example, save the message ID and skip it when it comes again."),
         step("Some messages always fail. After a few tries you move them to a separate place, called a dead letter queue. Then they do not block the others.",
              "Which number would you watch on a queue?",
              "Watch how old the oldest message is. If it grows, the workers are too slow or stuck.", wants_question=True)),
     "line": "A queue lets the user go on at once, and my workers are safe to run twice because messages can repeat."},
    {"id": "indexes", "title": "database indexes", "match": r"\b(?:(?:database|db|sql) index(?:es|ing)?|index(?:es|ing)|slow quer(?:y|ies))\b",
     "source": "https://www.postgresql.org/docs/current/using-explain.html",
     "steps": (
         step("An index is like the index of a book. The database can jump to the right rows and does not read the whole table.",
              "Then why not add an index on every column?",
              "Each index takes space and makes writes slower, because many changes must also update the index."),
         step("For an index on two columns, the order matters. An index on customer and then date helps a search by customer. "
              "It helps much less for a search by date only.",
              "Can you say why, with a phone book?",
              "A phone book is sorted by last name first. It is easy to find a last name, but not all people with one first name."),
         step("Do not guess. Ask the database for its plan. In Postgres the command is explain analyze. It runs the query and shows if an index was used. It really runs it, so be careful with updates and deletes.",
              "When can the database ignore a good index?",
              "When the table is small or the query needs most of the rows. Then reading the whole table is cheaper.")),
     "line": "I read the query plan first, then add the one index that this query needs, and I remember the cost for writes."},
    {"id": "rate-limiting", "title": "rate limiting", "match": r"\b(?:rate[- ]limit\w*|throttl\w+)\b",
     "source": "https://learn.microsoft.com/en-us/azure/architecture/patterns/throttling",
     "steps": (
         step("A rate limit says how many requests one client can send in a time. It protects the service, keeps it fair, and controls the cost.",
              "What should the server answer when a client sends too many?",
              "Status 429, too many requests. It can also say how long to wait, in the Retry-After header."),
         step("A common way is the token bucket. Tokens come in at a steady speed, and each request takes one. A full bucket allows a short burst.",
              "What happens when the bucket is empty?",
              "The request waits or gets refused until a new token comes."),
         step("With many servers, each one sees only a part of the traffic. So the count often sits in one shared place, such as Redis.",
              "What do you do if that shared place is down?",
              "Choose before it happens. Let requests pass to stay available, or block them to stay safe. It depends on the risk.")),
     "line": "I use a token bucket per client, answer 429 with a wait time, and decide early what happens when the limiter is down."},
    {"id": "auth", "title": "login and OAuth", "match": r"\b(?:oauth\w*|jwts?|authenticat\w+|authori[sz]\w+|log ?in and oauth|sso|single sign[- ]on)\b",
     "source": "https://auth0.com/docs/get-started/identity-fundamentals/authentication-and-authorization",
     "steps": (
         step("Two words sound the same. Authentication asks who you are. Authorization asks what you may do.",
              "A logged-in user opens another customer's invoice. Which check is missing?",
              "Authorization. We know who the user is, but nobody checked if this invoice is theirs."),
         step("OAuth lets an app act for you without your password. You approve it on the other site, and the app gets a token with limited rights.",
              "Why is a token better than the password?",
              "It has limited rights, it can end after a short time, and you can cancel it without changing your password."),
         step("A JWT is a signed token. The server can check the signature without asking a database. But the data inside can be read by anyone who has it.",
              "So what should you never put inside?",
              "Secrets. A normal JWT is signed, not hidden. Also keep its life short, because it is hard to cancel.")),
     "line": "The user logs in once, and on every request my server checks the session or token and what the user may do."},
    {"id": "testing", "title": "unit tests and end-to-end tests", "match": r"\b(?:unit tests?|integration tests?|end[- ]to[- ]end tests?|e2e|test(?:ing)? pyramid|software testing)\b",
     "source": "https://martinfowler.com/articles/practical-test-pyramid.html",
     "steps": (
         step("A unit test checks one small part. An integration test checks that parts work together. An end-to-end test uses the app like a user.",
              "Which kind is the slowest and breaks most easily?",
              "End-to-end tests, because they use the whole system."),
         step("The test pyramid says: many small tests, fewer integration tests, and very few end-to-end tests.",
              "Which flow is worth an end-to-end test?",
              "The flow that costs the most when it breaks, like login or payment."),
         step("When you fix a bug, first write a test that fails because of it. Then fix the code and see the test pass.",
              "Why should you see it fail first?",
              "It proves that the test really catches this bug.")),
     "line": "I write many small tests, a few end-to-end tests for the money paths, and one new test for each bug."},
    {"id": "release", "title": "safe releases", "match": r"\b(?:ci/?cd|c\.?i\.? c\.?d\.?|continuous (?:integration|delivery|deployment)|safe releases?|canary|feature (?:flags?|toggles?)|rollbacks?)\b",
     "source": "https://martinfowler.com/articles/feature-toggles.html",
     "steps": (
         step("Continuous integration means that small changes join the main code often, and tests run on each one. Small changes are easier to check and to undo.",
              "Why is a big change once a month more risky?",
              "Many things change together, so it is hard to see what broke."),
         step("A feature toggle hides new code behind a switch. You can send the code to production and turn the feature on later, for a few users first.",
              "What do you do when the errors go up?",
              "Turn the switch off. That is faster than a new release."),
         step("Before you turn it on, choose the numbers you will watch, such as errors, speed and sales. Decide which number means stop.",
              "What do you do with the switch when all is well?",
              "Remove it, if it was only for the release. Old switches make the code harder to read and to test.")),
     "line": "I release in small steps behind a switch, and I know before the start which number makes me stop."},
    {"id": "star", "title": "the STAR method", "match": r"\b(?:(?:the )?star (?:method|story|stories|answers?|format)|the star|behaviou?ral (?:questions?|interviews?)|tell a story)\b",
     "source": "https://capd.mit.edu/resources/the-star-method-for-behavioral-interviews",
     "steps": (
         step("STAR helps you tell a work story. Situation: where you were. Task: what had to be done. Action: what you did. Result: what changed.",
              "Which part should be the longest?",
              "The action. The interviewer wants to know what you did yourself."),
         step("Many people say we all the time. Then the interviewer cannot see your own part.",
              "How do you fix the sentence: we improved the page speed?",
              "Say your own part, for example: I found the slow query and added an index. The page became two times faster."),
         step("End with a result that you can check. A number is good. If you have no number, say what the user or the team could do after that.",
              "What do you say if the project failed?",
              "Say it plainly, say what you learned, and say what you do differently now.")),
     "line": "Situation and task in two sentences, my own action in detail, and a result that somebody could check."},
    {"id": "about-yourself", "title": "introducing yourself", "match": r"\b(?:(?:tell (?:me|them) )?about (?:yourself|myself)|introduc(?:e|ing) (?:myself|yourself)|my introduction|self[- ]introduction)\b",
     "source": "https://career.pennwest.edu/blog/2026/02/27/how-to-answer-the-tell-me-about-yourself-question-develop-an-elevator-pitch/",
     "steps": (
         step("This question is not your life story. Use three parts: what you do now, one thing from the past that fits, and why you want this job. Keep it near one minute.",
              "What is your first sentence, what do you do now?",
              "Say your role and one thing you are good at, for example: I'm a developer and I like to turn messy client problems into small tools."),
         step("For the past, choose one story that matches the job post. One good example is stronger than a list of ten tools.",
              "Which of your projects fits this job best?",
              "Pick the project where you did the same kind of work, and say the result in one sentence."),
         step("End with the future: why this company and why now. Then stop. A clear end is better than one more detail.",
              "Can you say your last sentence now?",
              "A good end names something real about the company, and says what you want to do there.")),
     "line": "Now, one fitting story, then why this job, in about one minute."},
    {"id": "discovery", "title": "the first talk with a client", "match": r"\b(?:(?:client|customer|user) (?:discovery|interviews?|talks?|needs)|discovery (?:calls?|talks?)|(?:first )?(?:talk|meeting) with (?:a |the )?(?:client|customer)|requirements)\b",
     "source": "https://www.gov.uk/service-manual/user-research/using-in-depth-interviews",
     "steps": (
         step("In the first talk, the client often asks for a solution, like: we need a chatbot. Your job is to find the problem behind it.",
              "What would you ask first?",
              "Ask about the last time it happened: what did you do, step by step, and where did it hurt?", wants_question=True),
         step("Ask open questions about real events. Would you use this is a weak question, because people cannot know what they will do later.",
              "How can you make that question better?",
              "Ask what they do today, how often, and what they already tried.", wants_question=True),
         step("Before you leave, agree on one small first step and one number that shows it worked. Say it back in simple words, so everyone heard the same thing.",
              "Which number could you use for a support team?",
              "For example, the time until the first good answer, or how many tickets a person still handles.", wants_question=True)),
     "line": "I ask about the last real case before I talk about a solution, and I leave with one small step and one number."},
    {"id": "system-design", "title": "system design interviews", "match": r"\b(?:system design|design interviews?|architecture (?:questions?|interviews?)|scal(?:e|ing|ability))\b",
     "source": "https://github.com/donnemartin/system-design-primer",
     "steps": (
         step("Do not draw first. Start with questions: who uses it, what are the two or three main actions, and how much traffic is there.",
              "Why ask about traffic?",
              "The size changes the design. One database can be enough for a small app."),
         step("Then draw the simplest version that works: client, service, database. Say the data you store and the main API calls. After that, find the weak point and fix it.",
              "What is often the first weak point when many people read data?",
              "The database. A cache or read copies can take the load."),
         step("Say your trade-offs aloud. For each choice, name what you win and what you pay. Then say how it fails and how you would notice.",
              "What do you pay when you add a cache?",
              "You can show old data, and you have one more part that can fail.")),
     "line": "I start with the questions, draw the smallest version, then grow it at the weak point and say what each choice costs."},
)

FIRST_CHOICE = ("rag", "about-yourself", "star", "system-design")
BY_ID = {lesson["id"]: lesson for lesson in LESSONS}


def lesson_by_id(lesson_id):
    return BY_ID.get(lesson_id)


def last_named(words, counts=lambda match: True):
    """The lesson whose topic is named last: "not RAG, teach me caching" means caching."""
    found = [(match.start(), lesson) for lesson in LESSONS for match in re.finditer(lesson["match"], words, re.I) if counts(match)]
    return max(found, key=lambda row: row[0])[1] if found else None


def find_lesson(words):
    return last_named(words)


# "My travel agent lost my ticket" is not about AI agents. These words need a word from work next to them.
EVERYDAY = re.compile(
    r"agents?|tokens?|scal(?:e|ing)|requirements|queues?|index(?:es|ing)?|retries|canary|rollbacks?|grounding|authori[sz]\w+|the star|tell a story|"
    r"(?:tell (?:me|them) )?about yourself|introduc(?:e|ing) yourself", re.I)
WORK_WORDS = re.compile(
    r"\b(?:ai|llms?|models?|prompts?|software|apps?|code|coding|databases?|sql|apis?|servers?|systems?|interviews?|engineer\w*|lessons?|"
    r"learn|study|teach|explain|prepare|practi[cs]e|answers?|questions?|design)\b|"
    r"\bwhat(?:['’]s| is| are) (?:an? )?(?:agents?|tokens?|queues?|index(?:es)?)\b", re.I)


# What can still follow the topic in a request: "explain RAG to me", but not "tell me about the Kafka book".
AFTER_TOPIC = re.compile(
    r"(?:['’]s)?(?: (?:to me|please|better|more|first|now|today|next|is|are|means?|works?|method|again|with you|(?:before|for|in) .*interview.*))*[ .!?]*", re.I)


def requested_lesson(words):
    """The topic must end the request, so the talk is about the topic itself."""
    about_work = WORK_WORDS.search(words)
    return last_named(words, lambda match: AFTER_TOPIC.fullmatch(words[match.end():]) and (about_work or not EVERYDAY.fullmatch(match[0])))


def topic_lesson(words):
    """Like find_lesson, but everyday words count only in talk about work."""
    about_work = WORK_WORDS.search(words)
    return last_named(words, lambda match: about_work or not EVERYDAY.fullmatch(match[0]))


# How speech recognition writes some topics. Used only when the topic ends a clear request or is the whole pick.
HEARD_AS = {
    "rag": r"r\.? ?(?:a\.? ?)?g|reg|rack|rug|rage|wreck|rek",
    "queues": r"(?:message |job |task )?cues?|message q'?s",
    "auth": r"log ?in(?: and \w+)?|o\.? ?auth|oh auth|awarth|oath",
    "idempotency": r"(?:item|idem|i'd am) ?poten\w+",
    "evals": r"e ?vals?|evils",
}


def heard_lesson(words):
    for name, sound in HEARD_AS.items():
        if re.search(rf"(?:^|\b(?:teach me|about|learn|study|explain|what) )(?:{sound})(?: is)?(?: please)?[ .!?]*$", words, re.I):
            return BY_ID[name]
    return None


def place(*names):
    return re.compile(rf"(?:^|\bthe )(?:{'|'.join(names)})(?: (?:one|topic|lesson)\b|(?:,? please)?[ .!?]*$)")


PLACES = (place("first", "1st", "number one"), place("second", "2nd", "number two"), place("third", "3rd", "number three"),
          place("fourth", "4th", "number four", "last"))


def lesson_by_place(words, offer):
    """"The second one" after Robin offered topics: the second title in her line."""
    offered = sorted((lesson for lesson in LESSONS if lesson["title"] in offer), key=lambda lesson: offer.index(lesson["title"]))
    for order, pattern in enumerate(PLACES):
        if pattern.search(words) and order < len(offered):
            return offered[order]
    return None


def lessons_for_job(job):
    """Lessons with a topic the job post names come first."""
    general = [BY_ID[name] for name in FIRST_CHOICE]
    if not job:
        return general
    text = " ".join([job["role"], job["details"], *(question["text"] for question in job["questions"])])
    named = [lesson for lesson in LESSONS if re.search(lesson["match"], text, re.I)]
    return named + [lesson for lesson in general if lesson not in named]
