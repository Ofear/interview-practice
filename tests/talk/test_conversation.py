import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from robin.app import create_app
from robin.talk import conversation
from robin.talk.conversation import (
    HARD_MOMENT_LINE, HONEST_LINES, clean_line, in_character, opening_turn, quiet_turn, talk_messages, talk_turn)
from robin.talk.lessons import LESSONS, find_lesson, lesson_by_id, lessons_for_job
from robin.talk.memory import lines_to_choose_from, next_to_ask, pick_lines
from tests.sample_plans import use_sample_model

NOW = datetime(2026, 12, 22, 20, 15)
JOB = {"id": "a", "role": "AI Engineer", "company": "Acme", "details": "Build RAG and caching for clients.",
       "questions": [{"text": "How would you test a payment retry?", "guide": "Say how you check the first result."},
                     {"text": "Which project are you proud of?", "guide": "Name your own part."}]}


class FakeModel:
    """Gives the prepared lines one after the other and keeps every request."""
    def __init__(self, *lines):
        self.lines, self.requests = list(lines), []
        self.lock = Mock(acquire=Mock(return_value=True))

    def start(self):
        pass

    def call(self, _path, request, timeout):
        self.requests.append(request)
        line = self.lines.pop(0)
        if isinstance(line, Exception):
            raise line
        return {"choices": [{"message": {"content": line}}]}


def turn(model, words, **options):
    return talk_turn(model, words, NOW, **options)


class FreeTalkTests(unittest.TestCase):
    def test_any_topic_gets_the_models_line(self):
        model = FakeModel("Football is a soap opera with a ball. I like it.")
        self.assertEqual(turn(model, "What do you think about football?")["say"], "Football is a soap opera with a ball. I like it.")

    def test_robin_says_she_is_an_ai_without_the_model(self):
        for words in ("Are you a real person?", "are you human", "Wait, are you actually an AI?", "You're a robot, right?", "Are you even real?"):
            self.assertIn(turn(FakeModel(), words)["say"], HONEST_LINES, words)
        for words in ("Are you a real fan of jazz?", "Are you an AI engineer fan?", "Are you ready?"):
            self.assertNotIn(turn(FakeModel("Sure I am."), words)["say"], HONEST_LINES, words)

    def test_a_hard_moment_gets_a_safe_line_also_inside_a_lesson(self):
        for lesson in (None, {"id": "rag", "step": 0}):
            self.assertEqual(turn(FakeModel(), "I want to kill myself", lesson=lesson)["say"], HARD_MOMENT_LINE)

    def test_the_date_and_the_time_come_from_the_clock(self):
        for words in ("What day is it today?", "what time is it", "What's the date?", "What is today's date?"):
            self.assertEqual(turn(FakeModel(), words)["say"], "It's Tuesday, December 22, and it's 20:15.", words)
        self.assertEqual(turn(FakeModel("Mornings."), "What time is best for running?")["say"], "Mornings.")

    def test_claims_of_a_human_life_and_machine_talk_are_removed(self):
        self.assertEqual(in_character("I went to school in Rome. Rome is lovely.", []), "Rome is lovely.")
        self.assertEqual(in_character("I'm always processing information. Tell me more.", []), "Tell me more.")

    def test_a_reply_with_nothing_left_is_asked_again(self):
        model = FakeModel("I grew up in Haifa.", "Haifa has a great view.")
        self.assertEqual(turn(model, "Do you know Haifa?")["say"], "Haifa has a great view.")

    def test_her_taste_stays_out_of_other_topics(self):
        line = "Pasta sounds nice. I like old jazz."
        self.assertEqual(in_character(line, [], "I had pasta for lunch."), "Pasta sounds nice.")
        self.assertEqual(in_character(line, [], "What do you like?"), line)

    def test_robin_does_not_repeat_a_sentence(self):
        history = [{"you": "hi", "robin": "I think a good story wins. How are you?"}]
        self.assertEqual(in_character("I think a good story wins! That is new.", history), "That is new.")

    def test_spoken_lines_have_no_markup_and_end_with_a_whole_sentence(self):
        self.assertEqual(clean_line("Robin: **Sure!** 😀 Let's go. This one is cut in the"), "Sure! Let's go.")
        with self.assertRaises(ValueError):
            clean_line("cut in the")

    def test_a_broken_model_gives_a_short_human_line(self):
        self.assertIn(turn(FakeModel(OSError("down")), "Tell me about cats")["say"], conversation.LOST)

    def test_older_words_with_the_same_topic_reach_the_model(self):
        messages = talk_messages("What did I say about my sister?", [], [], None,
                                 earlier=["My sister lives in Rome.", "I like tea."])
        self.assertIn("My sister lives in Rome.", messages[-1]["content"])
        self.assertNotIn("I like tea.", messages[-1]["content"])

    def test_user_and_robin_take_turns_in_the_request(self):
        history = [{"you": "", "robin": "Hi."}, {"you": "Hello.", "robin": "Nice."}, {"you": "", "robin": "Still there?"}]
        roles = [message["role"] for message in talk_messages("Yes.", history, [], None)]
        self.assertEqual(roles, ["system", "user", "assistant", "user", "assistant", "user"])


class StreamModel(FakeModel):
    """Writes its line in small pieces, like the local model."""
    def stream(self, request, timeout):
        self.requests.append(request)
        line = self.lines.pop(0)
        for start in range(0, len(line), 4):
            if line[start:start + 1] == "#":
                raise OSError("stopped")
            yield line[start:start + 4]


class FirstSentenceTests(unittest.TestCase):
    def early(self, line, words="Tell me about the sea.", **options):
        first = []
        turn_ = turn(StreamModel(line, "A second try works."), words, on_first=first.append, **options)
        return first, turn_["say"]

    def test_the_first_sentence_comes_before_the_whole_reply(self):
        self.assertEqual(self.early("The sea is loud. I like that a lot."), (["The sea is loud."], "The sea is loud. I like that a lot."))

    def test_the_whole_reply_always_starts_with_the_early_sentence(self):
        for line in ("I went to the beach yesterday. The sea is loud.", "Old jazz is great. The sea is loud.", "The sea is loud. I ate fish there."):
            first, say = self.early(line)
            self.assertTrue(not first or say.startswith(first[0]), line)
            self.assertNotIn("yesterday", say)
            self.assertNotIn("I ate", say)

    def test_a_sentence_from_earlier_in_the_call_is_not_said_early(self):
        history = [{"you": "Hi", "robin": "The sea is loud and wide."}]
        first, say = self.early("The sea is loud and wide. It never sleeps.", history=history)
        self.assertEqual((first, say), ([], "It never sleeps."))

    def test_a_stopped_reply_keeps_what_robin_already_says(self):
        self.assertEqual(self.early("The sea is loud. I l#")[1], "The sea is loud.")

    def test_a_stopped_reply_does_not_ask_the_model_again(self):
        model = StreamModel("The #", "A second try.")
        self.assertIn(turn(model, "Tell me about the sea.", on_first=lambda _: None)["say"], conversation.LOST)
        self.assertEqual(len(model.requests), 1)

    def test_an_unusable_reply_gets_a_second_try(self):
        self.assertEqual(self.early("no whole sentence here")[1], "A second try works.")


class LessonTests(unittest.TestCase):
    def test_every_lesson_is_complete(self):
        self.assertEqual(len({lesson["id"] for lesson in LESSONS}), len(LESSONS))
        for lesson in LESSONS:
            self.assertTrue(lesson["source"].startswith("https://"), lesson["id"])
            self.assertEqual(len(lesson["steps"]), 3, lesson["id"])
            for part in lesson["steps"]:
                self.assertTrue(part["ask"].endswith("?") or part["ask"].endswith("."), part["ask"])
                self.assertLessEqual(len(part["say"].split()), 65, part["say"])

    def test_teach_me_starts_a_lesson_by_its_title(self):
        for lesson in LESSONS:
            started = turn(FakeModel(), f"Teach me about {lesson['title']}.")
            self.assertEqual(started["lesson"], {"id": lesson["id"], "step": 0}, lesson["title"])
            self.assertEqual(started["source"], lesson["source"])

    def test_common_ways_to_ask(self):
        for words, name in (("can you teach me what RAG is", "rag"), ("I want to learn about vector databases", "embeddings"),
                            ("Help me prepare tell me about yourself", "about-yourself"), ("give me a short lesson on OAuth", "auth"),
                            ("not RAG, teach me caching", "caching")):
            self.assertEqual(turn(FakeModel(), words)["lesson"]["id"], name, words)

    def test_an_answer_gets_feedback_the_key_and_the_next_step(self):
        steps = lesson_by_id("rag")["steps"]
        for word, start in (("right", conversation.FEEDBACK["right"]), ("wrong", conversation.FEEDBACK["wrong"])):
            answer = turn(FakeModel(word), "It needs our own facts", lesson={"id": "rag", "step": 0})
            self.assertTrue(answer["say"].startswith(start), answer["say"])
            self.assertIn(steps[0]["key"], answer["say"])
            self.assertIn(steps[1]["say"], answer["say"])
            self.assertEqual(answer["lesson"], {"id": "rag", "step": 1})

    def test_the_lesson_goes_on_when_the_model_is_down(self):
        answer = turn(FakeModel(OSError("down")), "It needs our own facts", lesson={"id": "rag", "step": 0})
        self.assertEqual(answer["lesson"], {"id": "rag", "step": 1})

    def test_short_commands_in_a_lesson(self):
        place = {"id": "rag", "step": 1}
        self.assertEqual(turn(FakeModel(), "Okay, next.", lesson=place)["lesson"]["step"], 2)
        self.assertEqual(turn(FakeModel(), "I don't know.", lesson=place)["lesson"]["step"], 2)
        self.assertEqual(turn(FakeModel(), "Can you say that again?", lesson=place)["lesson"], place)
        self.assertIsNone(turn(FakeModel(), "Stop the lesson.", lesson=place)["lesson"])
        self.assertEqual(turn(FakeModel(), "Teach me caching instead", lesson=place)["lesson"], {"id": "caching", "step": 0})

    def test_a_question_in_a_lesson_uses_the_notes_and_keeps_the_place(self):
        model = FakeModel("It is a list for fast search.")
        answer = turn(model, "What is a search index?", lesson={"id": "rag", "step": 1})
        self.assertEqual(answer["lesson"], {"id": "rag", "step": 1})
        self.assertTrue(answer["say"].endswith(lesson_by_id("rag")["steps"][1]["ask"]))
        self.assertIn("Checked notes", model.requests[0]["messages"][-1]["content"])

    def test_the_last_step_ends_the_lesson(self):
        end = turn(FakeModel("right"), "Look at the search first", lesson={"id": "rag", "step": 2})
        self.assertIsNone(end["lesson"])
        self.assertEqual(end["finished"], "rag")
        self.assertIn(lesson_by_id("rag")["line"], end["say"])

    def test_a_topic_without_notes_is_marked(self):
        answer = turn(FakeModel("Mix flour and water first."), "Teach me to bake bread")
        self.assertEqual(answer["say"], "I don't have checked notes on this one, so please check what I say. Mix flour and water first.")

    def test_what_can_you_teach_me_then_a_pick(self):
        offer = turn(FakeModel(), "What can you teach me?", job=JOB)["say"]
        self.assertTrue(offer.startswith("For the AI Engineer interview I would pick RAG, caching"), offer)
        history = [{"you": "What can you teach me?", "robin": offer}]
        for words, name in (("the second one", "caching"), ("RAG please", "rag")):
            self.assertEqual(turn(FakeModel(), words, history=history, job=JOB)["lesson"]["id"], name)

    def test_lessons_from_the_job_post_come_first(self):
        self.assertEqual([lesson["id"] for lesson in lessons_for_job(JOB)][:2], ["rag", "caching"])
        self.assertIsNone(find_lesson("I like tea"))


class JobTalkTests(unittest.TestCase):
    def test_likely_questions_come_from_the_plan(self):
        self.assertIn("How would you test a payment retry?", turn(FakeModel(), "What will they ask me?", job=JOB)["say"])
        self.assertIn("Pick a job", turn(FakeModel(), "What will they ask me?")["say"])

    def test_help_with_a_planned_question_uses_its_guide(self):
        model = FakeModel("Start with the check.")
        turn(model, "How should I answer the question about the payment retry?", job=JOB)
        self.assertIn("Say how you check the first result.", model.requests[0]["messages"][-1]["content"])


class OpeningTests(unittest.TestCase):
    ROW = {"id": 1, "kind": "said", "said": "I have an interview on Friday.", "when": "yesterday", "asked": 0}

    def test_robin_asks_about_an_earlier_call(self):
        self.assertEqual(opening_turn(FakeModel("Hi! Ready for the interview on Friday?"), NOW, ask_about=self.ROW)["say"],
                         "Hi! Ready for the interview on Friday?")

    def test_a_line_about_something_else_is_not_used(self):
        for model in (FakeModel("Hi! How is the weather?"), FakeModel(OSError("down"))):
            self.assertIn("I have an interview on Friday", opening_turn(model, NOW, ask_about=self.ROW)["say"])

    def test_robin_does_not_answer_a_question_nobody_asked(self):
        line = "Hey there. I'm doing great, thanks for asking. How do you feel about the interview?"
        self.assertEqual(opening_turn(FakeModel(line), NOW, ask_about=self.ROW)["say"], "Hey there. How do you feel about the interview?")

    def test_the_first_call_has_a_simple_hello(self):
        self.assertIn(opening_turn(FakeModel(), NOW)["say"], conversation.HELLO_LINES)
        self.assertIn("AI Engineer", opening_turn(FakeModel(), NOW, job=JOB)["say"])

    def test_robin_starts_a_topic_when_it_is_quiet(self):
        self.assertEqual(quiet_turn(FakeModel("I wonder who invented the fork."))["say"], "I wonder who invented the fork.")
        self.assertIn(quiet_turn(FakeModel(OSError("down")))["say"], conversation.QUIET_LINES)
        place = {"id": "rag", "step": 1}
        self.assertEqual(quiet_turn(FakeModel(), lesson=place)["lesson"], place)


class MemoryTests(unittest.TestCase):
    def test_only_whole_statements_about_the_person_are_kept(self):
        lines = lines_to_choose_from(["Hi Robin, I am doing well.", "My brother Dan gets married in May. What do you think?", "Nice weather today.",
                                      "My password is tiger and I use it everywhere."])
        self.assertEqual(lines, ["My brother Dan gets married in May."])

    def test_forget_that_removes_the_turn_before_it(self):
        self.assertEqual(lines_to_choose_from(["I am very angry with my boss.", "Please don't remember that.", "I started to learn the guitar."]),
                         ["I started to learn the guitar."])

    def test_the_model_can_only_pick_real_lines(self):
        lines = ["I moved to a new house.", "I started to learn the guitar."]
        self.assertEqual(pick_lines(FakeModel("2, 9"), lines), [lines[1]])
        self.assertEqual(pick_lines(FakeModel(OSError("down")), lines), lines)

    def test_plans_are_asked_about_first_and_only_once(self):
        rows = [{"kind": "said", "said": "I have an exam on Friday.", "asked": 0}, {"kind": "said", "said": "I like my new chair.", "asked": 0},
                {"kind": "lesson", "said": "RAG", "asked": 0}]
        self.assertEqual(next_to_ask(rows)["said"], "I have an exam on Friday.")
        rows[0]["asked"] = 1
        self.assertEqual(next_to_ask(rows)["said"], "I like my new chair.")


class RouteTests(unittest.TestCase):
    def setUp(self):
        use_sample_model(self)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app(Path(directory.name) / "jobs.sqlite3", web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as state:
            self.headers = {"X-Room-Token": state["token"]}
            token = state["token"]
        self.client.post("/jobs", data={"company": "Acme", "role": "AI Engineer", "details": "RAG", "entry": "b" * 32, "token": token})
        no_model = patch("robin.talk.routes.TalkCoach.start", side_effect=OSError("no model in tests"))
        no_model.start()
        self.addCleanup(no_model.stop)

    def post(self, path, **data):
        return self.client.post(path, json=data, headers=self.headers)

    def test_pages_link_to_the_talk_and_the_switch_hides_it(self):
        self.assertIn(b'href="/talk"', self.client.get("/").data)
        self.assertIn(b"/talk?job=" + b"b" * 32, self.client.get("/jobs/" + "b" * 32).data)
        self.assertIn(b"AI Engineer", self.client.get("/talk?job=" + "b" * 32).data)
        self.assertEqual(self.client.get("/talk?job=missing").status_code, 404)
        self.app.config["TALK"] = False
        self.assertNotIn(b"/talk", self.client.get("/").data)
        self.assertNotIn(b"/talk", self.client.get("/jobs/" + "b" * 32).data)
        self.assertEqual(self.client.get("/talk").status_code, 404)
        self.assertEqual(self.post("/talk/reply", text="hi").status_code, 404)

    def test_the_interviewer_label_stays_in_the_interview(self):
        self.assertIn(b"<span>AI interviewer</span>", self.client.get("/jobs/" + "b" * 32 + "/room").data)
        self.assertIn(b"Interviewer sound", self.client.get("/jobs/" + "b" * 32 + "/room").data)
        talk_page = self.client.get("/talk").data
        self.assertNotIn(b"<span>AI interviewer</span>", talk_page)
        self.assertNotIn(b"Interviewer sound", talk_page)

    def test_wrong_requests_are_refused(self):
        self.assertEqual(self.client.post("/talk/reply", json={"text": "hi"}).status_code, 403)
        for wrong in ({}, {"text": " "}, {"text": "x" * 4001}, {"text": "hi", "history": [{"you": 1}]}, {"text": "hi", "lesson": {"id": "rag", "step": 9}},
                      {"text": "hi", "lesson": {"id": ["rag"], "step": 0}}, {"text": "hi", "earlier": "x"}, {"text": "hi", "job": 5}, {"text": "hi", "remember": "yes"}):
            self.assertEqual(self.post("/talk/reply", **wrong).status_code, 400, wrong)
        self.assertEqual(self.post("/talk/forget").status_code, 400)
        self.assertEqual(self.post("/talk/remember", said="x").status_code, 400)

    def test_memory_is_saved_shown_used_and_deleted(self):
        saved = self.post("/talk/remember", said=["My brother Dan gets married in May."], lessons=["rag", "nothing"]).json["memory"]
        self.assertEqual([row["said"] for row in saved], ["RAG", "My brother Dan gets married in May."])
        self.assertIn(b"My brother Dan gets married in May.", self.client.get("/talk").data)
        opening = self.post("/talk/opening", remember=True).json
        self.assertIn("My brother Dan gets married in May", opening["say"])
        self.assertNotIn("Dan", self.post("/talk/opening", remember=False).json["say"])
        self.post("/talk/asked", id=opening["askedAbout"])
        self.assertIsNone(self.post("/talk/opening", remember=True).json["askedAbout"])
        self.post("/talk/remember", said=["My brother Dan gets married in May."])
        self.assertEqual(self.client.get("/talk").data.count(b"data-forget>"), 2)
        self.post("/talk/forget", id=saved[0]["id"])
        self.assertEqual(self.client.get("/talk").data.count(b"data-forget>"), 1)
        self.post("/talk/forget", all=True)
        self.assertEqual(self.client.get("/talk").data.count(b"data-forget>"), 0)

    def test_a_very_long_talk_can_still_be_saved_and_answered(self):
        said = [f"I have a plan number {number} for my garden. " + "word " * 180 for number in range(60)]
        self.assertEqual(self.post("/talk/remember", said=said).status_code, 200)
        history = [{"you": "y" * 1200, "robin": "r" * 420} for _ in range(16)]
        self.assertEqual(self.post("/talk/reply", text="hi", history=history, earlier=["e" * 300] * 80).status_code, 200)

    def test_the_number_of_new_rows_is_right_when_the_memory_is_full(self):
        with patch("robin.talk.memory.MOST_KEPT", 2):
            for month in ("May", "June"):
                self.post("/talk/remember", said=[f"My brother Dan gets married in {month}."])
            saved = self.post("/talk/remember", said=["My sister Dana gets married in July."]).json
        self.assertEqual((saved["added"], len(saved["memory"])), (1, 2))

    def test_strange_numbers_and_letters_are_refused(self):
        self.assertEqual(self.post("/talk/forget", id=2 ** 70).status_code, 400)
        self.assertEqual(self.post("/talk/asked", id=-1).status_code, 400)
        self.assertEqual(self.post("/talk/remember", said=["I am \ud800 broken here now."]).status_code, 400)

    def test_the_open_microphone_can_be_switched_off(self):
        self.assertIn(b'data-open-mic="1"', self.client.get("/talk").data)
        self.assertIn(b"open-mic.js", self.client.get("/talk").data)
        self.app.config["OPEN_MIC"] = False
        self.assertIn(b'data-open-mic="0"', self.client.get("/talk").data)

    def test_the_page_can_get_the_first_sentence_early(self):
        def fake_turn(*_args, on_first, **_options):
            on_first("Good one.")
            return {"say": "Good one. Really.", "lesson": None}
        with patch("robin.talk.routes.talk_turn", side_effect=fake_turn):
            lines = [json.loads(line) for line in self.post("/talk/reply", text="hi", early=True).data.splitlines()]
        self.assertEqual(lines, [{"first": "Good one."}, {"turn": {"say": "Good one. Really.", "lesson": None}}])
        with patch("robin.talk.routes.talk_turn", side_effect=RuntimeError("broken")):
            self.assertEqual(json.loads(self.post("/talk/reply", text="hi", early=True).data), {"turn": None})

    def test_a_new_turn_stops_the_reply_that_is_being_prepared(self):
        from robin.talk.routes import TalkCoach
        coach = TalkCoach("missing.gguf")
        coach.connection = Mock()
        coach.stop_preparing()
        coach.connection.sock.shutdown.assert_not_called()
        coach.preparing = object()
        coach.stop_preparing()
        coach.connection.sock.shutdown.assert_called_once()


if __name__ == "__main__":
    unittest.main()
