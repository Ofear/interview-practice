import json
import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup

from tests.practice_room import PracticeRoom


class PracticeRoundTests(unittest.TestCase):
    def setUp(self):
        self.fixture = PracticeRoom()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        self.job = self.fixture.job
        self.overview = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        self.urls = [link["href"] for link in self.overview.select("#rounds a")]

    def room(self, index):
        return BeautifulSoup(self.client.get(self.urls[index]).data, "html.parser").select_one("#room")

    def test_default_call_and_independent_rollback_switches(self):
        room = self.room(0)
        self.assertTrue(room.select_one("#auto-turn").has_attr("checked"))
        face = room.select_one(".human-robin")
        self.assertIsNotNone(face)
        for path in [face.img["src"], face.canvas["data-film"], "/static/robin/still.webp"]:
            response = self.client.get(path)
            try:
                self.assertEqual(response.status_code, 200)
                self.assertGreater(len(response.data), 1024)
            finally:
                response.close()
        self.fixture.app.config["HANDS_FREE"] = False
        self.assertFalse(self.room(0).select_one("#auto-turn").has_attr("checked"))
        self.assertIsNotNone(self.room(0).select_one(".human-robin"))
        self.fixture.app.config["HUMAN_AVATAR"] = False
        self.assertIsNotNone(self.room(0).select_one("#mouth"))

    def test_each_stage_shows_its_saved_questions_and_identity(self):
        # The test job is a technical role, so a coding and a design round follow the three usual rounds.
        self.assertEqual([self.room(i)["data-kind"] for i in range(len(set(self.urls)))],
                         ["screen", "work", "team", "coding", "design"])
        for index, name in enumerate(("screen", "work", "team")):
            room = self.room(index)
            self.assertEqual(room["data-kind"], name)
            self.assertEqual(
                [q["text"] for q in json.loads(room.select_one("#question-data").string)],
                [
                    li.contents[0].strip()
                    for li in self.overview.select("#rounds details")[index].select("li")
                ],
            )
        response = self.client.post(
            self.job + "/rounds", data=dict(token=self.fixture.token, title="Final review", kind="team",
                plan=self.overview.select_one('#rounds input[name="plan"]')["value"])
        )
        self.assertEqual(response.status_code, 303)
        updated = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        self.assertEqual([link["href"] for link in updated.select("#rounds a")][:len(self.urls)], self.urls)
        self.assertEqual(len(updated.select("#rounds a")), len(self.urls) + 1)
        foreign = self.fixture.add_job("Build mobile apps")
        self.assertEqual(self.client.get(foreign + "/room?" + urlsplit(self.urls[1]).query).status_code, 404)

    def kinds(self, job):
        page = BeautifulSoup(self.client.get(job).data, "html.parser")
        return [BeautifulSoup(self.client.get(a["href"]).data, "html.parser").select_one("#room")["data-kind"]
                for a in page.select("#rounds a")]

    def add_role(self, role):
        return self.client.post("/jobs", data={"entry": uuid4().hex, "company": "Example", "role": role,
            "details": "Python", "token": self.fixture.token}).location

    def test_technical_roles_get_coding_and_design_once(self):
        self.assertEqual(self.kinds(self.job), ["screen", "work", "team", "coding", "design"])
        self.assertEqual(self.kinds(self.job), ["screen", "work", "team", "coding", "design"])
        self.assertEqual(self.kinds(self.add_role("Account Manager")), ["screen", "work", "team"])
        self.fixture.app.config["TECHNICAL_ROUNDS"] = False
        self.assertEqual(self.kinds(self.add_role("Data Engineer")), ["screen", "work", "team"])

    def test_new_jobs_do_not_all_get_the_same_coding_task(self):
        titles = set()
        for entry in ("00000000", "00000001", "00000002"):
            job = self.client.post("/jobs", data={"entry": entry + "0" * 24, "company": "Example", "role": "Data Engineer",
                                                  "details": "Python", "token": self.fixture.token}).location
            page = BeautifulSoup(self.client.get(job).data, "html.parser")
            titles.add(next(s.text for s in page.select("#rounds summary") if s.text.startswith("4. Coding")))
        self.assertEqual(len(titles), 3)

    def test_jobs_saved_before_the_change_keep_their_rounds(self):
        self.fixture.app.config["TECHNICAL_ROUNDS"] = False
        old_job = self.add_role("Data Engineer")
        self.fixture.app.config["TECHNICAL_ROUNDS"] = True
        self.assertEqual(self.kinds(old_job), ["screen", "work", "team"])

    def test_only_software_roles_count_as_technical(self):
        from robin.technical.exercises import TECHNICAL_ROLE
        for role in ("Forward Deployed Engineer", "Applied AI Engineer", "Data Scientist", "Full Stack Developer", "Solutions Architect"):
            self.assertTrue(TECHNICAL_ROLE.search(role), role)
        for role in ("Civil Engineer", "Sales Engineer", "Landscape Architect", "Data Entry Clerk", "Head of AI Sales"):
            self.assertFalse(TECHNICAL_ROLE.search(role), role)

    def test_company_answers_quote_the_post_or_leave_the_question_open(self):
        from robin.jobs.job_excerpt import posting_excerpt
        posting = "Build Python tools. Our office is in Tel Aviv. We work hybrid."
        self.assertEqual(posting_excerpt("Which office?", posting), "Our office is in Tel Aviv.")
        self.assertEqual(posting_excerpt("What salary do you pay Python developers?", posting), "")
        self.assertEqual(posting_excerpt("How many rounds?", posting), "")
        self.assertEqual(posting_excerpt("How much will I get paid?", "Help customers pay bills."), "")
        self.assertEqual(posting_excerpt("How many interview rounds?", "Design our order process."), "")
        self.assertEqual(posting_excerpt("What is the salary?", "Base pay starts at ₪40,000."), "Base pay starts at ₪40,000.")
        salary = "The salary range is 40,000 to 45,000 shekels per month."
        self.assertEqual(posting_excerpt("What salary range applies to this role given my years of experience based on what I have done?",salary),salary)
        self.assertEqual(posting_excerpt("Based on my experience, what is the salary?",salary),salary)
        self.assertEqual(posting_excerpt("Where is the team based?",salary),"")
        reply = self.fixture.post(self.room(0)["data-posting"], {"question":"What Python tools will I build?"})
        self.assertIn(reply.json["excerpt"], "Build Python tools for bank payments")
        self.assertTrue(reply.json["excerpt"])

    @patch("robin.language_model.LocalCoach.compare", side_effect=OSError("offline"))
    def test_fresh_question_uses_its_own_skill_guide(self, _coach):
        url = self.fixture.add_job("Build Python API integrations") + "/room"
        room = BeautifulSoup(self.client.get(url).data, "html.parser").select_one("#room")
        plan = json.loads(room.select_one("#question-data").string)
        number = next(i for i,q in enumerate(plan) if q.get("guide_url"))
        pair={"index":number,"before":"I did not know.","after":"I would roll back the release and I would check the logs."}
        retry = self.fixture.post(room["data-compare"],pair).json
        fresh = self.fixture.post(room["data-compare"],{**pair,"variant":"fresh"}).json
        self.assertTrue(any("first request" in item["label"] for item in retry["work"]))
        self.assertFalse(any("first request" in item["label"] for item in fresh["work"]))
        self.assertTrue(any("recover" in item["label"] for item in fresh["better"]))

    @patch("robin.language_model.LocalCoach.work_sample")
    def test_ai_chooses_timing_only_in_a_work_round(self, choose):
        for index in (0, 2, 1):
            node = self.room(index)
            call = lambda pos: self.fixture.post(
                node["data-work"], {"plan": node["data-plan"], "index": pos, "answer": "I used Python."}
            )
            if index != 1:
                self.assertFalse(call(0).json["open"])
                choose.assert_not_called()
                continue
            choose.return_value = False
            self.assertFalse(call(0).json["open"])
            choose.return_value = True
            offered = call(0).json
            self.assertTrue(offered["open"])
            self.assertEqual(offered["origin"], "Robin")
            self.assertIn("payments", offered["prompt"])
            self.assertEqual(choose.call_args.args[-1], "I used Python.")
            choose.side_effect = OSError("Offline")
            self.assertFalse(call(0).json["open"])
            self.assertEqual(call(1).json["origin"], "Round plan")
            self.assertTrue(call(2).json["open"])
            self.assertEqual(call(999).status_code, 400)
            self.fixture.app.config["WORK_SAMPLES"] = False
            self.assertFalse(call(2).json["open"])

    def test_saved_hint_count_must_match_the_coding_task(self):
        practical = self.room(1)
        work = {"index": 0, "prompt": practical["data-final-brief"], "origin": "Robin", "value": "input -> result"}
        state = {**self.fixture.state, "plan": practical["data-plan"], "phase": "main", "work": {**work, "hints": [1, 3]}}
        key = self.client.get(practical["data-save"]).headers["X-Create-Key"]
        create = {"action": "create", "writeId": uuid4().hex, "createKey": key, "state": state}
        self.assertEqual(self.fixture.post(practical["data-save"], create).status_code, 400)
        practical = self.room(3)
        self.assertEqual(practical["data-kind"], "coding")
        save = practical["data-save"]
        work = {"index": 0, "prompt": practical["data-final-brief"], "origin": "Robin", "value": "def f(): pass"}
        for hints, status in ((["2", 3], 400), ([4, 3], 400), ([1], 400), ([0, 10], 400)):
            state = {**self.fixture.state, "plan": practical["data-plan"], "phase": "main", "work": {**work, "hints": hints}}
            key = self.client.get(save).headers["X-Create-Key"]
            create = {"action": "create", "writeId": uuid4().hex, "createKey": key, "state": state}
            self.assertEqual(self.fixture.post(save, create).status_code, status, hints)
        # A new coding task has no hint count yet; later saves add it.
        state = {**self.fixture.state, "plan": practical["data-plan"], "phase": "main", "work": work}
        create = {"action": "create", "writeId": uuid4().hex, "createKey": self.client.get(save).headers["X-Create-Key"], "state": state}
        self.assertEqual(self.fixture.post(save, create).status_code, 200)
        update = {**create, "action": "update", "revision": create["writeId"], "writeId": uuid4().hex,
                  "state": {**state, "work": {**work, "hints": [2, 3]}}}
        self.assertEqual(self.fixture.post(save, update).status_code, 200)
        self.assertEqual(self.client.get(save).json["state"]["work"]["hints"], [2, 3])

    def test_round_saves_are_private_independent_and_delete_with_job(self):
        first, practical = self.room(0), self.room(1)
        state = {
            **self.fixture.state,
            "plan": practical["data-plan"],
            "phase": "main",
            "work": {
                "index": 0,
                "prompt": practical["data-final-brief"],
                "origin": "Robin",
                "value": "input -> result",
                "follow": "How would you check it?",
                "reply": "I would test the output.",
            },
        }
        save = practical["data-save"]
        key = self.client.get(save).headers["X-Create-Key"]
        create = {"action": "create", "writeId": uuid4().hex, "createKey": key, "state": state}
        self.assertEqual(self.fixture.post(save, create).status_code, 200)
        self.assertEqual(self.client.get(save).json["state"]["work"], state["work"])
        self.assertNotIn("state", self.client.get(first["data-save"]).json)
        self.assertNotIn("state", self.client.get(self.fixture.save).json)
        self.assertIn("In progress", self.client.get(self.job).get_data(as_text=True))
        bad_state = {**state, "work": {**state["work"], "prompt": "Other job"}}
        update = {
            **create,
            "action": "update",
            "revision": create["writeId"],
            "writeId": uuid4().hex,
            "state": bad_state,
        }
        self.assertEqual(self.fixture.post(save, update).status_code, 400)
        self.assertEqual(
            self.client.post(self.job + "/delete", data={"token": self.fixture.token}).status_code, 303
        )
        with sqlite3.connect(self.fixture.database) as db:
            for table in ("round_checkpoints", "round_slots", "practice_rounds"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0)
