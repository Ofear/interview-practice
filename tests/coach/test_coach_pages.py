import json
import sqlite3
from datetime import date, timedelta
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.talk.memory import remember, saved_memory
from tests.practice_room import PracticeRoom

RUN = "c" * 32


class CoachPagesTests(PracticeRoom):
    def page(self, url=None):
        return BeautifulSoup(self.client.get(url or self.job).data, "html.parser")

    def form(self, url, **fields):
        return self.client.post(url, data={"token": self.token, **fields})

    def report(self, answers, run=RUN, **more):
        return self.post(self.job + "/room/practised", {"plan": self.state["plan"], "run": run,
                                                        "answers": [{"index": index, "answers": [text], "pace": 140} for index, text in enumerate(answers)], **more})

    def choose_day(self, days=5):
        return self.form(self.job + "/interview-day", day=(date.today() + timedelta(days=days)).isoformat())

    def test_the_job_page_shows_a_plan_after_you_choose_the_day(self):
        self.assertEqual(self.page().select(".daily-plan li"), [])
        self.assertEqual(self.choose_day().status_code, 303)
        steps = self.page().select(".daily-plan ol li")
        self.assertEqual(len(steps), 6)
        self.assertEqual(self.client.get(steps[0].a["href"]).status_code, 200)
        self.assertIn("Today for Example", self.client.get("/").get_data(as_text=True))
        self.form(self.job + "/interview-day", day="")
        self.assertEqual(self.page().select(".daily-plan ol li"), [])

    def test_a_wrong_day_is_not_saved(self):
        for day in ("soon", "2020-01-01", (date.today() + timedelta(days=500)).isoformat()):
            self.assertEqual(self.form(self.job + "/interview-day", day=day).status_code, 400)

    def test_the_memory_compares_two_practices_and_reminds_you(self):
        weak, strong = ["It was fine."] * 3, ["I built a tool because it was slow. I asked the clients and errors fell from 40 to 5. I checked the logs."] * 3
        self.assertEqual(self.report(weak).json, {"better": [], "work": []})
        self.assertIn("One thing from your earlier practice", self.page(self.job + "/room").select_one("#room")["data-start-line"])
        self.assertTrue(self.report(strong, "d" * 32).json["better"])
        self.assertIn("What Robin remembers about your answers", self.page().get_text())
        self.assertEqual(self.form("/practice-history/forget", back=self.job).location, self.job)
        self.assertNotIn("What Robin remembers about your answers", self.page().get_text())

    def test_an_old_report_reads_the_memory_and_never_writes(self):
        self.report(["It was fine."] * 3)
        self.report(["I built a tool. Errors fell from 40 to 5."] * 3, "d" * 32)
        self.assertTrue(self.report([], "d" * 32).json["better"])
        self.form("/practice-history/forget", back=self.job)
        self.assertEqual(self.report([], "d" * 32).json, {"better": [], "work": []})
        self.assertNotIn("What Robin remembers about your answers", self.page().get_text())

    def test_the_report_checks_what_it_gets(self):
        self.assertEqual(self.report(["Fine."], plan="old").status_code, 409)
        self.assertEqual(self.report(["Fine."], run="../x").status_code, 400)
        self.assertEqual(self.report(["x" * 4001]).status_code, 400)
        self.assertEqual(self.report(["Fine."] * 60).status_code, 400)

    def test_deleting_a_job_deletes_its_plan_and_memory(self):
        self.choose_day()
        self.report(["It was fine."])
        self.form(self.job + "/delete")
        with sqlite3.connect(self.database) as conn:
            self.assertEqual([conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("practice_history", "interview_days")], [0, 0])

    def test_questions_of_the_real_interview_become_the_next_round(self):
        told = self.post(self.job + "/told", {"said": ["They asked me how I test my code."]})
        self.assertEqual(told.json, {"added": 1})
        page = self.page()
        self.assertIn("how you test your code", page.select_one("#asked").text)
        plan = page.select_one('#after-interview [name="plan"]')["value"]
        response = self.form(self.job + "/next-round", plan=plan, title="Second talk", asked="How do you test your code?\nWhy did you choose Python?")
        self.assertEqual(response.status_code, 303)
        rounds = self.page().select("#rounds > details")
        added = next(item for item in rounds if "Second talk" in item.summary.text)
        self.assertEqual([row.small.text.split(" · ")[0].strip() for row in added.select("li")],
                         ["Asked in your interview"] * 2 + ["AI practice from the job"] * 3)
        self.assertEqual(self.client.get(added.a["href"]).status_code, 200)
        self.assertEqual(self.page().select_one("#asked").text.strip(), "")

    def test_what_you_take_back_is_not_kept(self):
        for said in (["They asked me about my long illness.", "Please do not remember that."], ["They asked me how I test.", "Forget everything I said."]):
            self.assertEqual(self.post(self.job + "/told", {"said": said}).json, {"added": 0}, said)
        self.assertEqual(self.post(self.job + "/told", {"said": ["\ud800"]}).status_code, 400)

    def test_robin_does_not_promise_what_she_will_not_keep(self):
        with patch("robin.talk.conversation.ask_model", return_value="Good question."):
            turn = self.post("/talk/reply", {"job": self.job.rsplit("/", 1)[1], "remember": True, "text": "They asked me how I kill a stuck process."}).json
        self.assertNotEqual(turn["origin"], "Your next round")

    def test_no_question_is_lost_when_there_are_many(self):
        for number in range(15):
            self.post(self.job + "/told", {"said": [f"They asked me about topic {number}, in many more words than this one."]})
        page = self.page()
        asked = page.select_one("#asked").text
        self.assertEqual(len(asked.splitlines()), 12)
        with patch("robin.talk.conversation.ask_model", return_value="That is a lot of questions."):
            turn = self.post("/talk/reply", {"job": self.job.rsplit("/", 1)[1], "remember": True, "text": "They asked me how I test my code."}).json
        self.assertNotEqual(turn["origin"], "Your next round")
        fields = {"plan": page.select_one('#after-interview [name="plan"]')["value"], "title": "Next"}
        self.assertEqual(self.form(self.job + "/next-round", asked=asked + "\nOne more question?", **fields).status_code, 400)
        self.assertEqual(self.form(self.job + "/next-round", asked=asked, **fields).status_code, 303)

    def test_coding_practice_can_also_be_forgotten(self):
        stage = next(item for item in self.page().select("#rounds > details") if "Coding" in item.summary.text).a["href"]
        room = self.page(stage).select_one("#room")
        self.post(room["data-practised"], {"plan": room["data-plan"], "run": RUN, "answers": [{"index": 0, "answers": ["Sorted?"], "pace": 130}]})
        self.assertIn("Forget my practice history", self.page().get_text())

    def test_new_questions_in_a_copy_keep_the_interview_day(self):
        self.choose_day()
        self.post(self.job + "/told", {"said": ["They asked me how I test my code."]})
        self.post(self.save, {"action": "create", "createKey": self.create_key, "revision": None, "writeId": "e" * 32, "state": self.state})
        plan = self.page().select_one('.plan-form [name="plan"]')["value"]
        with sqlite3.connect(self.database) as conn:
            pack = json.loads(conn.execute("SELECT pack FROM jobs").fetchone()[0])
        with patch("robin.app.build_pack", return_value=pack):
            copy = self.form(self.job + "/refresh", plan=plan).location.split("#")[0]
        self.assertNotEqual(copy, self.job)
        self.assertEqual(len(self.page(copy).select(".daily-plan ol li")), 6)
        self.assertIn("test your code", self.page(copy).select_one("#asked").text)
        self.assertEqual(self.page().select(".daily-plan ol li"), [])

    def test_a_repeated_lesson_counts_for_today(self):
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            remember(conn, date.today() - timedelta(days=9), [], ["RAG"])
            self.assertEqual(remember(conn, date.today(), [], ["RAG"]), 0)
            self.assertEqual([(row["said"], row["when"]) for row in saved_memory(conn, date.today())], [("RAG", "earlier today")])

    def test_the_next_round_needs_questions(self):
        self.assertEqual(self.form(self.job + "/next-round", plan="x", title="Next", asked=" ").status_code, 400)
        self.assertEqual(self.form(self.job + "/next-round", plan="x", title="Next", asked="Why us?").status_code, 409)

    def test_everything_can_be_switched_off(self):
        self.app.config["COACH"] = False
        self.assertIsNone(self.page().select_one("#plan"))
        self.assertIsNone(self.page(self.job + "/room").select_one("#remember-practice"))
        self.assertEqual(self.choose_day().status_code, 404)

    def test_robin_says_the_plan_at_the_start_of_a_talk(self):
        self.choose_day()
        turn = self.post("/talk/opening", {"job": self.job.rsplit("/", 1)[1]}).json
        self.assertIn("Your interview is in 5 days. For today I picked this", turn["say"])

    def test_robin_keeps_a_question_only_when_she_may_remember(self):
        job = self.job.rsplit("/", 1)[1]
        with patch("robin.talk.conversation.ask_model", return_value="That sounds hard. What did you say?"):
            for remember, origin in ((True, "Your next round"), (False, "Robin wrote this with local AI")):
                turn = self.post("/talk/reply", {"job": job, "remember": remember, "text": "They asked me how I test my code."}).json
                self.assertEqual(turn["origin"], origin)
