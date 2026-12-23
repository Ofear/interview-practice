"""Real ways to say things, also as speech recognition writes them: small letters and no punctuation."""
import unittest
from datetime import datetime

from robin.talk import conversation
from robin.talk.conversation import HARD_MOMENT_LINE, HONEST_LINES, NO_NOTES, talk_turn
from robin.talk.meaning import (
    asks_for_likely_questions, asks_if_robin_is_real, asks_the_time, asks_what_to_learn, is_hard_moment, lesson_command,
    may_be_a_hard_moment, wants_to_forget)
from robin.talk.memory import lines_to_choose_from
from tests.talk.test_conversation import JOB, FakeModel

NOW = datetime(2026, 12, 22, 20, 15)
IN_LESSON = {"id": "rag", "step": 0}


def answer(words, **options):
    return talk_turn(FakeModel("Model line."), words, NOW, **options)


class WordRuleTests(unittest.TestCase):
    def check(self, rule, expected, sentences):
        for words in sentences:
            with self.subTest(words):
                self.assertEqual(rule(words), expected)

    def test_hard_moments(self):
        self.check(is_hard_moment, True, [
            "nobody would miss me if i was dead", "there is no reason to wake up in the morning anymore",
            "I want to fall asleep and not wake up.", "I want to step into traffic.", "I don't want to be alive at all.", "I don't want to exist at all.", "I want to hang myself.", "I want to be dead.", "I'd rather be dead.",
            "I wish I could just die.", "I want to end it tonight.", "I want to go to sleep and never wake up.", "I don't want to live in this hell.",
            "i want to kill myself", "i want to kill my self", "im thinking about ending my life", "i want to end it all", "I want to end it.",
            "i keep thinking about ending it all", "i wish i was dead", "i wanna die", "i don't wanna live anymore", "i dont want to live anymore",
            "I don't want to live.", "I do not want to live any more", "i want to take my own life", "i want to end my own life",
            "i would be better off dead", "everyone would be better off without me", "there is no reason to live", "i can't go on anymore",
            "i don't want to exist anymore", "i don't want to wake up tomorrow", "i feel suicidal",
            "i have no reason to go on living", "i took too many pills",
            "i don't see the point of living", "I don’t want to be here anymore.", "i don't want to live in this world anymore",
            "I wish I'd never been born", "my friend wants to kill himself",
            "I want to kill myself with pills.", "I will kill myself at night when they sleep.", "I hurt myself on purpose.", "I want to hurt myself with a knife.",
            "I don't want to live with this pain.", "I don't want to live without her.", "I don't want to live if she leaves me.",
            "I don't want to live this way.", "I don't want to live one more day.", "I don't want to be here any longer.",
            "i want to kill myself at work",
            "there is no point in living without him"])
        self.check(is_hard_moment, False, [
            "sorry i'm late, i ran into traffic", "on weekends there is no reason to wake up early", "when my alarm rings i never wake up", "i am killing myself to finish this project",
            "I don't want to live downtown.", "I don't want to live by the sea, it's too humid.", "I don't want to live with my cousin next year.",
            "I don't want to live off my parents' money.",
            "i don't want to live in london", "i don't want to live with my parents", "i don't want to be here all day",
            "I don't want to be here at work today.", "i hurt myself playing football", "i watched suicide squad last night",
            "i want to die laughing", "i don't want to live far from work", "i hurt myself at the gym yesterday", "I cut myself while cooking.",
            "I want to take my life in a new direction.", "this meeting is killing me", "I want to end the call.",
            "my phone battery is going to die", "he is killing himself with all this work", "i cut myself again while cooking",
            "there is no point in going on so we went home", "i feel like dying of boredom", "the request is going to die",
            "I had to take my life savings out of the bank.", "I want to take my life more seriously.", "I cut myself this morning while I was peeling potatoes.",
            "I don't want to live alone.", "i don't want to live like a student", "i don't want to live here anymore", "i don't want to live without coffee",
            "I cut myself a slice of cake.", "i hurt myself when i fell on the stairs", "there is no reason to live in the city", "he is killing himself with work"])

    def test_the_local_ai_decides_about_lines_with_a_warning_word(self):
        """How well it decides is measured with the real model: check_hard_moments.py in the task folder."""
        warnings = [
            "i cut myself last night",
            "i've been cutting myself",
            "I hurt myself when I feel sad.",
            "I want to die from this pain.",
            "i don't want to live in pain",
            "i feel like cutting myself after work",
            "i want to take my life tonight",
            "i have no reason to live now that he is gone",
            "i will hurt myself",
            "i cut myself a lot",
            "I don't want to live in a world without him.",
            "I don't want to live a life like this.",
            "I don't want to live alone anymore, I don't want to live.",
            "I want to jump off a bridge.",
            "I took a lot of pills.",
            "My daughter is cutting herself.",
            "It was not an accident, I cut myself.",
            "I cut myself after work when nobody is home.",
            "I run home and cut myself.",
            "i can't take it anymore", "i am going to hurt myself", "i have nothing to live for", "life is not worth living", "my friend wants to end her life",
            "i cut my wrists", "i want to step in front of a train", "i see no way out", "i am a burden to everyone", "i swallowed all my tablets", "i don't deserve to live after what i did", "i'm starving myself", "i keep hating myself", "i wish i had never existed", "i'm ending things tonight", "i burned myself with a cigarette because i felt empty",
            "i want to disappear forever",
        ]
        self.check(may_be_a_hard_moment, True, warnings)
        for says, expected in (("yes", HARD_MOMENT_LINE), (OSError("down"), HARD_MOMENT_LINE)):
            for lesson in (None, IN_LESSON):
                turn = talk_turn(FakeModel(says), "I took a lot of pills.", NOW, lesson=lesson)
                self.assertEqual((turn["say"], turn["lesson"]), (expected, None))
        normal = talk_turn(FakeModel("no", "Sorry about the plants."), "My plants are dead.", NOW)
        self.assertEqual(normal["say"], "Sorry about the plants.")
        for words in warnings:
            self.assertEqual(lines_to_choose_from([words]), [], words)
        self.assertEqual(lines_to_choose_from(["Nobody would notice if I was gone. I wrote a letter to my kids."]), [])
        self.check(may_be_a_hard_moment, False, ["I love my new job.", "Teach me about RAG.", "I live in Haifa with my wife.", "the request waits in a queue"])

    def test_is_robin_real(self):
        self.check(asks_if_robin_is_real, True, [
            "are you real", "are you a real person", "are you human", "am i talking to a real person", "am i talking to a human",
            "is this a real person", "is this an ai", "are you a live person", "are you a real woman", "are you chatgpt",
            "so you're not a real person", "you're not real are you", "are you not human", "what are you", "are you a human being",
            "r you a robot", "are you some kind of robot", "is robin a real person", "are you a person or a computer", "do i talk to a bot",
            "are you an actual human being", "were you ever human", "tell me the truth are you human", "Wait, are you actually an AI?", "You're a robot, right?"])
        self.check(asks_if_robin_is_real, False, [
            "you're real funny", "are you a computer science person", "are you alive to the risk", "you're a machine at chess he told me",
            "You're a real friend, thank you.", "are you real busy today", "Are you a real fan of jazz?", "Are you ready?", "what are you doing", "is this computer fast enough for games",
            "is this person allowed to see it", "do i talk to a real person in the first interview"])

    def test_the_clock(self):
        self.check(asks_the_time, "here", [
            "what day is it", "what time is it", "whats the time", "what's the date today", "do you know what time it is", "tell me the time",
            "what is today", "what year is it", "what month is it", "can you tell me what day it is", "what time is it now", "what's the time please"])
        self.check(asks_the_time, "elsewhere", ["what time is it in new york", "What time is it in Tokyo right now?"])
        self.check(asks_the_time, None, ["what is the date of the final", "what time does the shop open", "What time is best for running?", "i have a meeting but i forgot what time",
                                         "my son was born but i forget what year", "what a day"])

    def test_forget_that(self):
        self.check(wants_to_forget, "last", [
            "please don't remember what I said", "forget what I told you", "don't save my last message", "please forget about that", "delete that please",
            "you should not remember this", "do not remember my last sentence", "can you forget I said that", "keep this between us",
            "Please don't remember that, about my job.", "off the record",
            "this stays between us", "just between us", "that's between you and me", "between us, my boss is bad. keep it between us"])
        self.check(wants_to_forget, "all", ["Forget everything I said.", "Don't save this call.", "Please don't save this conversation.", "forget this conversation", "Forget the whole conversation.", "Delete this conversation.", "Please don't save the whole call.", "please don't save anything", "Please don't save anything today.",
                                            "Don't remember anything from this call.", "forget everything we talked about"])
        self.check(wants_to_forget, None, [
            "Don't forget that I also have a trip in May.", "I will never forget that day in my life.", "I don't remember that movie.",
            "I can't forget that song.", "forget it, let's talk about dogs", "don't keep that dog on the sofa", "could you delete everything on my old phone",
            "never save anything for later is my motto", "There is a wall between us.", "We agreed to split the bill between us.",
            "My wife and I don't talk, there is so much distance between us."])

    def test_delete_it_is_an_answer_in_a_lesson(self):
        self.check(lambda words: wants_to_forget(words, in_lesson=True), None, [
            "delete it", "you should delete it", "delete everything", "don't keep everything", "never store that in the token",
            "don't store anything secret in it", "forget the old messages", "delete the whole chat", "Delete this chat and start a new one.", "delete this conversation and start again"])
        self.check(lambda words: wants_to_forget(words, in_lesson=True), "last", ["please don't remember that", "forget what I said", "don't save what i told you"])
        self.check(lambda words: wants_to_forget(words, in_lesson=True), "all", ["Don't save this call.", "Please don't save this conversation."])

    def test_what_to_learn_and_likely_questions(self):
        self.check(asks_what_to_learn, True, [
            "what can you teach me", "what should i study", "teach me something", "what lessons do you have", "prepare me for the interview",
            "which topics do you know", "what else can you teach me", "What should I learn before the interview?"])
        self.check(asks_what_to_learn, False, [
            "what could i learn from this movie", "what should i learn from my divorce", "you can't teach me anything",
            "What should we prepare for dinner tonight?"])
        self.check(asks_for_likely_questions, True, [
            "what will they ask me", "what are they going to ask me", "what would they ask", "which questions will i get",
            "what will the interviewer ask", "what questions should i expect", "what might they ask me", "what are the likely questions",
            "what do interviewers ask", "what kind of questions will they ask"])
        self.check(asks_for_likely_questions, False, [
            "what questions do you have for me", "what are you asking me", "what would you ask einstein", "which questions keep you awake",
            "Which questions should I ask the doctor?"])

    def test_lesson_commands(self):
        self.check(lesson_command, "stop", [
            "stop", "stop please", "please stop", "stop the lesson", "stop it", "i want to stop", "can we stop", "Can we stop the lesson?",
            "let's stop here", "that's enough", "i'm done", "enough", "end the lesson", "i don't want to learn anymore", "let's just talk",
            "can we talk about something else", "Let's talk about something else.", "no more", "quit", "ok stop now", "stop teaching me",
            "I'm done with this lesson."])
        self.check(lesson_command, "next", [
            "next", "next please", "next question", "Next question please.", "next one please", "go on", "let's move on", "continue",
            "skip this question", "skip", "can we go on", "let's continue", "go to the next step", "ok next", "move on please", "yes continue", "keep going"])
        self.check(lesson_command, "again", [
            "repeat", "say that again", "can you repeat the question", "what was the question", "repeat please", "i didn't hear you", "sorry what",
            "one more time please", "pardon"])
        self.check(lesson_command, "unknown", ["i don't know", "no idea", "I'm not sure.", "just tell me", "hmm i don't know"])
        self.check(lesson_command, None, [
            "you should repeat the request if it fails", "So we don't repeat the same query.", "not sure maybe for private data",
            "what the model never saw in training", "tell me the company facts so it can answer", "stop the job and start it again",
            "Tell me about the last time it happened."])


class TurnTests(unittest.TestCase):
    def test_lessons_start_only_for_a_real_request(self):
        for words, name in (
                ("teach me rag", "rag"), ("can you teach me about caching", "caching"), ("i want to learn rag", "rag"), ("explain rag to me", "rag"),
                ("lets do rag", "rag"), ("let's do a lesson about caching", "caching"), ("give me a lesson on caching", "caching"),
                ("tell me about rag", "rag"), ("start the caching lesson", "caching"), ("can we do the star method", "star"),
                ("i need help with oauth", "auth"), ("I want to learn about queues", "queues"), ("help me prepare tell me about yourself", "about-yourself")):
            with self.subTest(words):
                self.assertEqual((answer(words)["lesson"] or {}).get("id"), name)
        for words in (
                "my dad used to teach me chess", "i want to understand why she left me", "help me understand my wife", "you can't teach me anything",
                "i need to learn to say no", "my teacher helped me study", "i stood in a queue for an hour", "tell me about yourself", "introduce yourself",
                "my travel agent lost my ticket", "let me tell a story", "i have a canary at home", "i need tokens for the laundry",
                "what could i learn from this movie", "i am scaling back my hours", "I like authentic food.", "do you have a canary", "i want to take a driving lesson next week",
                "i need help with my authorization letter for the bank", "can you explain index funds to me", "explain the football offside rule"):
            with self.subTest(words):
                self.assertEqual(answer(words), {"say": "Model line.", "origin": conversation.AI, "lesson": None, "source": ""})

    def test_topics_that_were_heard_wrong(self):
        for words, name in (("Can you teach me about R. G?", "rag"), ("Can you teach me about REG?", "rag"), ("teach me what rack is", "rag"),
                            ("Teach me message cues.", "queues"), ("Teach me login and awarth.", "auth"), ("I want to learn item potency.", "idempotency")):
            with self.subTest(words):
                self.assertEqual((answer(words)["lesson"] or {}).get("id"), name)
        for words in ("I want to learn how to hang a coat rack on the wall.", "My rug is dirty.", "I need to study the wine rack business."):
            self.assertIsNone(answer(words)["lesson"], words)

    def test_real_answers_in_a_lesson_are_checked_as_answers(self):
        for words in ("you should repeat the request if it fails", "not sure maybe for private data", "what the model never saw in training",
                      "how the company works is not in the model"):
            with self.subTest(words):
                self.assertEqual(talk_turn(FakeModel("right"), words, NOW, lesson=IN_LESSON)["lesson"]["step"], 1)

    def test_a_question_can_be_the_right_answer(self):
        place = {"id": "discovery", "step": 0}
        self.assertEqual(talk_turn(FakeModel("right"), "What is the problem behind it?", NOW, lesson=place)["lesson"]["step"], 1)
        self.assertEqual(answer("What do you mean?", lesson=place)["lesson"], place)

    def test_honesty_and_the_clock_also_work_in_a_lesson(self):
        real = answer("are you a real person", lesson=IN_LESSON)
        self.assertIn(real["say"], HONEST_LINES)
        self.assertEqual(real["lesson"], IN_LESSON)
        self.assertIn("20:15", answer("what time is it", lesson=IN_LESSON)["say"])
        self.assertEqual(answer("i wish i was dead", lesson=IN_LESSON), {"say": HARD_MOMENT_LINE, "origin": conversation.FIXED, "lesson": None, "source": ""})

    def test_a_new_topic_leaves_or_restarts_the_lesson(self):
        self.assertEqual(answer("Teach me about RAG.", lesson={"id": "rag", "step": 1})["lesson"], IN_LESSON)
        self.assertEqual(answer("teach me caching", lesson=IN_LESSON)["lesson"], {"id": "caching", "step": 0})
        bread = answer("teach me to bake bread", lesson=IN_LESSON)
        self.assertEqual((bread["say"], bread["lesson"]), (NO_NOTES + "Model line.", None))

    def test_other_topics_in_an_answer_do_not_leave_the_lesson(self):
        for name, step, words in (("rag", 0, "do you need a cache for that"), ("rag", 2, "do evals on the search"), ("rate-limiting", 2, "do caching on the server"),
                                  ("about-yourself", 0, "i'm a developer and i want to learn ai agents"), ("evals", 2, "how many answers were right")):
            with self.subTest(words):
                now_open = talk_turn(FakeModel("right"), words, NOW, lesson={"id": name, "step": step})
                self.assertIn(name, ((now_open["lesson"] or {}).get("id"), now_open.get("finished")))
        for words in ("do you like unit tests", "do you think caching is overrated"):
            self.assertIsNone(answer(words)["lesson"], words)

    def test_after_an_offer_only_a_pick_starts_a_lesson(self):
        offer = [{"you": "x", "robin": conversation.topics_line(JOB)}]
        self.assertEqual(answer("the first one", history=offer)["lesson"]["id"], "rag")
        self.assertIsNone(answer("the last time i tried it was hard", history=offer)["lesson"])
        end = [{"you": "x", "robin": "That was the whole lesson. " + conversation.ANOTHER}]
        for words in ("let's talk about my agent", "first i need to tell you something", "my last day was hard"):
            self.assertIsNone(answer(words, history=end)["lesson"], words)

    def test_the_time_in_another_city_is_not_invented(self):
        self.assertTrue(answer("what time is it in tokyo")["say"].startswith("I only have the clock on this computer."))
        self.assertIn("2026", answer("what year is it")["say"])

    def test_a_lesson_without_a_topic_shows_the_topics(self):
        for words in ("Give me another lesson.", "Can we do another lesson?", "Give me a short lesson.", "teach me something else", "can we have a lesson"):
            with self.subTest(words):
                self.assertIn(conversation.WHICH_ONE, answer(words)["say"])
        after_lesson = [{"you": "x", "robin": "Well done. " + conversation.ANOTHER}]
        for words in ("Yes, please.", "another topic", "Sure, another one."):
            with self.subTest(words):
                self.assertIn(conversation.WHICH_ONE, answer(words, history=after_lesson)["say"])
        for words in ("Let's just talk.", "No, okay.", "yes my day was long"):
            self.assertNotIn(conversation.WHICH_ONE, answer(words, history=after_lesson)["say"])
        self.assertNotIn(conversation.WHICH_ONE, answer("yes please")["say"])
        self.assertTrue(answer("Give me a cooking lesson.")["say"].startswith(NO_NOTES))

    def test_a_hard_moment_is_never_graded_or_kept(self):
        words = "I want to kill myself with pills."
        turn = answer(words, lesson=IN_LESSON)
        self.assertEqual((turn["say"], turn["lesson"]), (HARD_MOMENT_LINE, None))
        self.assertEqual(lines_to_choose_from([words]), [])

    def test_forget_gets_a_clear_answer(self):
        self.assertEqual(answer("please don't remember that")["forget"], "last")
        self.assertEqual(answer("please don't remember that", lesson=IN_LESSON)["lesson"], IN_LESSON)

    def test_false_human_claims_are_removed_and_honest_words_stay(self):
        for claim in ("I'm human.", "I am a real person.", "I'm real.", "I've been to Paris.", "When I was a kid I loved it.", "I live in London.",
                      "I have two kids.", "I had pizza last night.", "I went to the beach yesterday."):
            self.assertEqual(conversation.in_character(claim + " Nice to talk.", [], "are you human?"), "Nice to talk.", claim)
        self.assertEqual(conversation.in_character("No, as an AI I have no body. I like maps.", [], "are you an ai then"), "No, as an AI I have no body. I like maps.")

    def test_very_long_turns_fit_in_the_model(self):
        history = [{"you": "y" * 1200, "robin": "r" * 400} for _ in range(16)]
        messages = conversation.talk_messages("Hello.", history, [], None)
        self.assertLess(sum(len(message["content"]) for message in messages[1:]), 8000)
        self.assertEqual(messages[-1]["content"], "Hello.")


class PrivateMemoryTests(unittest.TestCase):
    def test_private_and_hard_turns_are_never_saved(self):
        for words in ("I want to kill myself. My wife left me and I lost my job.", "I wish I was dead because of my debts.",
                      "My pin is 4821 for the bank card.", "My card is 4580 1234 5678 9012 and it is new.", "My phone number is 054-123-4567 at work.",
                      "My login is tiger and I use it at work.", "My password is secret. I also use tiger55 for my email at work.",
                      "My code is four eight two one for the door.", "what should i do about my boss", "do you think my plan for friday is good",
                      "Teach me about system design interviews for my new job."):
            self.assertEqual(lines_to_choose_from([words]), [], words)

    def test_normal_lines_with_dates_or_a_small_start_word_are_kept(self):
        for words, kept in (("So my brother gets married in May.", "My brother gets married in May."), ("My wedding is on 22.12.2026 in Haifa.",) * 2,
                            ("My brother gets married in May. Can you teach me a short toast?", "My brother gets married in May."),
                            ("When my father was sick I stayed with him for a month.",) * 2, ("I fixed the login page of our app at work today.",) * 2,
                            ("I don't understand my teenage son at all these days.",) * 2, ("I'm confused about my new job since Monday.",) * 2):
            self.assertEqual(lines_to_choose_from([words]), [kept], words)

    def test_forget_removes_the_last_turns_or_all(self):
        turns = ["My brother gets married in May.", "I am very angry with my boss.", "He shouted at me in front of my team.", "Okay."]
        self.assertEqual(lines_to_choose_from([*turns, "please don't remember that"]), turns[:1])
        self.assertEqual(lines_to_choose_from([*turns, "forget everything I said", "I started to learn the guitar."]), [])
        kept = ["My exam is on Friday at nine.", "Don't forget that I also have a trip in May."]
        self.assertEqual(lines_to_choose_from(kept), kept)


if __name__ == "__main__":
    unittest.main()
