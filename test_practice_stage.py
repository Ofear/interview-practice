import json
import sqlite3
import tempfile
import unittest
from test_plan_samples import use_sample_model
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from bs4 import BeautifulSoup

import research
from answer_review import RULES, compare_answers
from app import create_app
from live_words import LiveWords

JOB = "Forward Deployed Engineer"
TODAY = date(2026, 12, 1)
LEAD = "https://www.fdehub.org/p/one-conversation"


class PrivatePracticeTests(unittest.TestCase):
    def setUp(self):
        use_sample_model(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "practice.db"
        self.app = create_app(self.database, web_enabled=False)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as state:
            self.token = state["token"]
        self.headers = {"X-Room-Token": self.token}
        self.job = self.add_job("Build Python tools for bank payments")
        self.save = self.job + "/room/save"
        self.create_key = self.client.get(self.save).headers["X-Create-Key"]
        self.state = {"plan": BeautifulSoup(self.client.get(self.job+"/room").data, "html.parser").select_one("#room")["data-plan"],
                      "phase": "hello", "minutes": 30, "elapsed": 125, "index": 0, "entries": [],
                      "baseline": [], "termsText": "SQL", "background": "Private practice notes"}

    def add_job(self, details):
        return self.client.post("/jobs", data={"entry": uuid4().hex, "company": "Example", "role": JOB,
            "details": details, "token": self.token}).location

    def post(self, url, payload):
        return self.client.post(url, json=payload, headers=self.headers)

    def questions(self, job):
        overview = BeautifulSoup(self.client.get(job).data, "html.parser")
        rows = overview.select(".questions li")
        room = BeautifulSoup(self.client.get(job + "/room").data, "html.parser")
        plan = json.loads(room.select_one("#question-data").string)
        self.assertEqual([q["text"] for q in plan], [row.a.text for row in rows])
        self.assertEqual([q["origin"] for q in plan], [row.span.text for row in rows])
        for q, row in zip(plan, rows):
            scratch = BeautifulSoup(self.client.get(row.a["href"]).data, "html.parser")
            self.assertEqual(scratch.h2.text, q["text"])
            if q["source"]:
                self.assertEqual(scratch.select_one(".credit a")["href"], q["source"])
        return plan

    def test_same_plan_in_every_view_and_same_title_different_work(self):
        bank = self.questions(self.job)
        site = self.questions(self.add_job("Deliver TypeScript tools to construction crews"))
        self.assertIn("payments", bank[0]["text"])
        self.assertIn("construction", site[0]["text"])
        self.assertIn("Python", bank[1]["text"])
        self.assertIn("TypeScript", site[1]["text"])
        self.assertTrue(all(a["text"] != b["text"] for a, b in zip(bank, site)))
        self.assertEqual(bank, self.questions(self.job))

    def test_old_job_keeps_source_wording_and_never_searches_on_reopen(self):
        source = {"text": "What did you build?", "origin": "Reported question", "source": LEAD}
        report = {"url": LEAD, "title": "A report", "place": "Place unconfirmed", "published": TODAY.isoformat()}
        old = {"questions": [source, {"text": "Old question", "origin":"App wrote this for the job", "source":None}],
               "reports": [report], "checked": "2026-11-30", "online": False}
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE jobs SET pack=?", (json.dumps(old),))
        with patch("research.live_reports") as search:
            plan = self.questions(self.job)
            self.assertEqual(plan[0], source)
            self.assertEqual(plan, self.questions(self.job))
            search.assert_not_called()
        with sqlite3.connect(self.database) as db:
            stored = json.loads(db.execute("SELECT pack FROM jobs").fetchone()[0])
        self.assertEqual(stored["questions"], plan)
        self.assertEqual(stored["checked"], old["checked"])

    def test_retry_evidence_and_missing_or_lost_detail(self):
        url = self.job + "/room/compare"
        vague, precise = "Our team worked on it.", "I built a payment check. Errors fell from 12 to 3."
        data = {"index": 1, "before": vague, "after": precise}
        result = self.post(url, data).json
        self.assertEqual(len(result["better"]), 2)
        self.assertTrue(all(item["quote"] in precise for item in result["better"]))
        with patch("room_engine.LocalCoach.compare", side_effect=OSError):
            lost = self.post(url, {**data, "before": precise, "after": vague}).json
            self.assertFalse(lost["better"])
            self.assertTrue(all(item["previous"] in precise for item in lost["work"]))
            self.assertEqual(self.post(url, {**data, "after": vague}).json["summary"], "The words are the same.")
            negated = self.post(url, {**data, "after": "I never built a payment check."}).json
            self.assertFalse(negated["better"])
        self.assertEqual(self.post(url, {**data, "index": -1}).status_code, 400)
        self.assertEqual(self.client.post(url, json=data).status_code, 403)
        self.assertEqual(self.post(url, {**data, "plan":"old plan"}).status_code, 409)
        self.assertEqual(self.post(self.job+"/room/feedback", {"index":1, "answer":precise, "plan":"old plan"}).status_code, 409)

    def test_model_comparison_cannot_attribute_invented_words(self):
        coach = Mock()
        coach.compare.return_value = {"action": {"earlier":"", "later":"I led the team"},
                                      "result": {"earlier":"", "later":"I doubled revenue"}}
        result = compare_answers({"text":"What did you do?", "skill":"ownership"},
                                 "The team helped.", "I listened.", coach)
        self.assertFalse(result["better"])

    def test_attribution_condition_and_negation_in_both_comparison_paths(self):
        question = {"text":"What did you do?", "skill":"ownership"}
        cases = [
            ("My colleague said, “I built a dashboard.” Our aim is to cut wait time from 40 minutes to 20.", set()),
            ("I was away from 2 to 3.", set()),
            ("I went for lunch from 2 to 3.", set()),
            ("Errors fell from twelve to three.", {"result"}),
            ("Errors fell from twelve per day to three per day.", {"result"}),
            ("Errors fell from 12 per day to 3 per day.", {"result"}),
            ("Our goal is to cut the wait from forty minutes to twenty.", set()),
            ("If I built a payment check, the team could save time.", set()),
            ("I built the database without help. Errors fell from 7 to 2.", {"action", "result"}),
            ("I did not test the old tool, but I built a new one.", {"action"}),
        ]
        for text, wanted in cases:
            coach = Mock()
            coach.compare.return_value = {"action": {"earlier":"", "later":text},
                                          "result": {"earlier":"", "later":text}}
            found = compare_answers(question, "The team helped.", text, coach)
            self.assertEqual({row["label"] for row in found["better"]},
                             {RULES[k][0] for k in wanted}, text)
        outcome = compare_answers(question, "We did the work.", "The client adopted the new tool.")
        self.assertEqual(outcome["better"][0]["label"], "You described an outcome someone could observe.")
        measured = compare_answers(question, "The client adopted the new tool.", "Errors fell from twelve per day to three per day.")
        self.assertEqual(measured["better"][0]["label"], "You added a number to your result.")
        changed = compare_answers(question, "I coded the dashboard.", "I built the dashboard.")
        self.assertFalse(changed["better"])

    def test_factual_retry_guide_needs_a_safe_step(self):
        question = next(q for q in research.build_pack("Example", "FDE", "Work with an API", False, TODAY)["questions"] if q.get("guide_url"))
        for answer in ("Idempotency key.", "I would drop the idempotency key and send a new request.",
                       "I would retry immediately with a new idempotency key."):
            coach = Mock()
            coach.compare.return_value = {"safe_retry":{"earlier":"", "later":answer}}
            result = compare_answers(question, "I would ask.", answer, coach)
            self.assertFalse(result["better"])
            self.assertIn("first request", result["work"][0]["label"])
        safe = "I would check the original ticket status before sending another request."
        self.assertEqual(compare_answers(question, "I would ask.", safe)["better"][0]["quote"], safe)

    def test_generic_job_terms_do_not_choose_a_false_domain(self):
        for role, details in [("Recruiter", "Recruit independent contractors for hotel staffing"),
                              ("Blood bank nurse", "Provide direct patient care in the blood bank. The role never handles billing or payments."),
                              ("Software Engineer", "Design PostgreSQL database tables. Our focus is database schema construction and query tuning.")]:
            questions = research.build_pack("Example", role, details, False, TODAY)["questions"]
            self.assertFalse(any("site tablet" in q["text"].lower() or "payments appear twice" in q["text"] for q in questions))

    def test_checkpoint_recovery_race_retry_expiry_and_job_deletion(self):
        self.assertEqual(self.client.get(self.save).json, {"revision": None})
        create = {"action": "create", "createKey": self.create_key, "revision": None, "state": self.state, "writeId": uuid4().hex}
        revision = self.post(self.save, create).json["revision"]
        self.assertEqual(self.post(self.save, create).json["revision"], revision)
        self.assertEqual(self.post(self.save, {**create, "state": {**self.state, "elapsed": 300}}).status_code, 409)
        change = {**create, "action":"update", "revision": revision, "writeId":uuid4().hex,
                  "state":{**self.state, "phase":"main"}}
        new_rev = self.post(self.save, change).json["revision"]
        self.assertEqual(self.post(self.save, {**change, "writeId":uuid4().hex}).status_code, 409)
        reopened = create_app(self.database, web_enabled=False).test_client()
        self.assertEqual(reopened.get(self.save).json["state"], change["state"])
        self.assertEqual(self.post(self.save, {"action":"delete", "revision":new_rev}).status_code, 200)
        self.assertEqual(self.post(self.save, change).status_code, 409)
        self.assertEqual(self.post(self.save, create).status_code, 409)
        create = {**create, "createKey": self.client.get(self.save).headers["X-Create-Key"], "writeId":uuid4().hex}
        self.assertEqual(self.post(self.save, create).status_code, 200)
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE checkpoints SET expires=0")
        self.assertEqual(create_app(self.database, web_enabled=False).test_client().get(self.save).json, {"revision":None})
        self.assertEqual(self.post(self.save, create).status_code, 409)
        create = {**create, "createKey": self.client.get(self.save).headers["X-Create-Key"], "writeId":uuid4().hex}
        self.assertEqual(self.post(self.save, create).status_code, 200)
        self.client.post(self.job + "/delete", data={"token":self.token})
        self.assertEqual(self.post(self.save, change).status_code, 404)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM checkpoints").fetchone(), (0,))

    def test_checkpoint_input_and_duration_switch(self):
        for fields in ({"minutes":15}, {"phase":"unknown"}, {"index":9}, {"elapsed":-1},
                       {"handsFree":"false"}, {"longPauses":1}, {"entries":[{}]}, {"baseline":[None]}, {"phase":"follow"}, {"background":None}):
            response = self.post(self.save, {"action":"create", "createKey":self.client.get(self.save).headers["X-Create-Key"], "revision":None, "writeId":uuid4().hex,
                                             "state":{**self.state, **fields}})
            self.assertEqual(response.status_code, 400, fields)
        for minute in (0, 30, 45, 60):
            payload = {"action":"create", "createKey":self.client.get(self.save).headers["X-Create-Key"], "revision":None, "writeId":uuid4().hex, "state":{**self.state, "minutes":minute}}
            rev = self.post(self.save, payload).json["revision"]
            self.post(self.save, {"action":"delete", "revision":rev})
        self.app.config["TIMED_ENABLED"] = False
        self.assertEqual(self.client.get(self.save).status_code, 404)
        self.assertNotIn(b'id="duration"', self.client.get(self.job+"/room").data)
        self.assertEqual(self.client.get(self.job+"/practice/1").status_code, 200)

    def test_live_lead_uses_the_read_article_and_keeps_writer_questions_out(self):
        body = ("Head of FDE at Example\nA journalist asks: What do you love about your work?\n"
                "In the way we do interviews, coming from the decomposition style of interview, the case changes.")
        def read(company, role):
            return research.live_reports(company, role, TODAY)
        with patch("research.discover_fde", return_value=[LEAD]), patch("research.discover_web", return_value=([], 0)), \
             patch("research.discover_dev", return_value=[]), patch("research.read_article", return_value=("A talk", "2026-11-17", body)):
            found, errors = read("Example", "FDE")
            self.assertEqual((len(found), errors), (1, 0))
            self.assertEqual((found[0].kind, found[0].quote, found[0].origin), ("Hiring lead", "", "Found online"))
            self.assertFalse(read("Other", "FDE")[0])
            self.assertFalse(read("Example", "Designer")[0])
        self.assertTrue(research.supported_url(LEAD))

    def test_other_hiring_lead_comparison_and_journalist_prompts(self):
        body = "Director of FDE at Example\nDo you give a coding exercise?\nWe ask candidates to design a system."
        article = ("An interview", "2026-11-20", body)
        with patch("research.read_article", return_value=article):
            report = research.report_from_article(LEAD, "Example", "FDE", TODAY)
            self.assertEqual((report.theme, report.quote), ("design", ""))
        with patch("research.read_article", return_value=(*article[:2], body.replace("We ask", "We never ask"))):
            self.assertIsNone(research.report_from_article(LEAD, "Example", "FDE", TODAY))

    def test_denied_company_rounds_do_not_supply_questions(self):
        for line in ("Our interviews include no coding exercise.",
                     "We ask candidates to explain why we no longer run a coding exercise.",
                     "We ask candidates about teamwork instead of a coding exercise.",
                     "Our interviews include everything except a coding exercise.",
                     "We ask candidates to talk about their previous interviews, such as the system design round at another company."):
            self.assertIsNone(research.hiring_lead_report(LEAD, "A talk", "2026-11-17",
                "Head of FDE at Example\n" + line, "Example", "FDE"))

    def test_live_words_order_and_cleanup(self):
        decoder = Mock()
        decoder.AcceptWaveform.return_value = False
        decoder.PartialResult.return_value = '{"partial":"hel"}'
        decoder.FinalResult.return_value = '{"text":"hello"}'
        stream = LiveWords(lambda: decoder, 30)
        self.assertEqual(stream.read("one", 0, b"aa", False), "hel")
        with self.assertRaises(ValueError): stream.read("one", 0, b"aa", False)
        self.assertEqual(stream.read("one", 1, b"", True), "hello")
        self.assertFalse(stream.active)
        with self.assertRaises(ValueError): stream.read("one", 2, b"", True)
        stream.read("one", 0, b"aa", False)
        stream.discard("one")
        self.assertFalse(stream.active)
