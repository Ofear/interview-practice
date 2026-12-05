import json
import sqlite3
import unittest
from urllib.parse import urlsplit
from uuid import uuid4
from unittest.mock import patch

from bs4 import BeautifulSoup

import test_employer
import test_practice_stage


class PracticeRoundTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_practice_stage.PrivatePracticeTests()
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
        self.assertEqual(len(set(self.urls)), 3)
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
            self.job + "/rounds", data=dict(token=self.fixture.token, title="Final review", kind="team")
        )
        self.assertEqual(response.status_code, 303)
        updated = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        self.assertEqual([link["href"] for link in updated.select("#rounds a")][:3], self.urls)
        self.assertEqual(len(updated.select("#rounds a")), 4)
        foreign = self.fixture.add_job("Build mobile apps")
        self.assertEqual(self.client.get(foreign + "/room?" + urlsplit(self.urls[1]).query).status_code, 404)

    def test_company_answers_quote_the_post_or_leave_the_question_open(self):
        from job_excerpt import posting_excerpt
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

    @patch("room_engine.LocalCoach.compare", side_effect=OSError("offline"))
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

    @patch("room_engine.LocalCoach.work_sample")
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


class HiringRoundTests(unittest.TestCase):
    def setUp(self):
        self.s = test_employer.EmployerTests()
        self.s.setUp()
        self.addCleanup(self.s.doCleanups)
        self.s.post(
            self.s.owner,
            "/rounds",
            role="Developer",
            stage="Practical",
            minutes="60",
            skill0="Design",
            question0="What will you build?",
            guide0="Explain the plan.",
            follow0="How will you test it?",
            work0="Write a small plan.",
            skill1="Trade-offs",
            question1="What could change?",
            guide1="Name a cost.",
        )
        self.target = self.s.get(self.s.owner, "/desk")
        self.target = (
            BeautifulSoup(self.target.data, "html.parser")
            .select_one("form[action$='/invite']")["action"]
            .split("/")[2]
        )

    def progress(self, payload):
        page = self.s.get(self.s.candidate, "/interview")
        token = BeautifulSoup(page.data, "html.parser").select_one("input[name=token]")["value"]
        return self.s.candidate.post(
            "/interview/progress", base_url=test_employer.BASE, json=payload, headers={"X-Room-Token": token}
        )

    def next_candidate(self):
        desk = BeautifulSoup(self.s.get(self.s.owner, "/desk").data, "html.parser")
        key = desk.select_one('a[href*="#invite="]')["href"].split("#invite=")[1]
        candidate = self.s.app.test_client()
        self.assertEqual(self.s.login(candidate, key).status_code, 303)
        return candidate, desk.select_one('a[href^="/reports/"]')["href"]

    def test_joining_by_text_keeps_the_employer_microphone_off(self):
        lobby = BeautifulSoup(self.s.get(self.s.candidate, "/interview").data, "html.parser")
        self.assertIsNotNone(lobby.select_one(".human-robin"))
        self.assertTrue(lobby.select_one("[name=voice]").has_attr("checked"))
        self.s.post(self.s.candidate, "/interview/accept", consent="yes")
        room = BeautifulSoup(self.s.get(self.s.candidate, "/interview").data, "html.parser")
        self.assertFalse(room.select_one("#auto-turn").has_attr("checked"))
        self.assertIsNotNone(room.select_one("#finish-interview"))

    def test_voice_choices_restore_without_marking_an_answer(self):
        self.s.post(self.s.candidate, "/interview/accept", consent="yes", voice="yes")
        prefs = dict(version=0, write=str(uuid4()), index=0, elapsed=2, responses={}, paused=False,
                     handsFree=False, longPauses=True)
        self.assertEqual(self.progress({**prefs, "handsFree":"no"}).status_code, 400)
        self.assertEqual(self.progress(prefs).json, {"version":1})
        self.assertEqual(self.progress(prefs).json, {"version":1})
        page = BeautifulSoup(self.s.get(self.s.candidate, "/interview").data, "html.parser")
        saved = json.loads(page.select_one("#saved-progress").text)
        self.assertEqual((saved["responses"], saved["handsFree"], saved["longPauses"]), ({}, False, True))

    def test_four_rounds_need_separate_invites_and_named_reviews(self):
        s = self.s
        report = self.s.report
        self.assertEqual(s.post(s.owner, report + "/next-round", round=self.target).status_code, 409)
        for n in range(1, 5):
            lobby = s.get(s.candidate, "/interview").get_data(as_text=True)
            self.assertIn(f"Round {n} ·", lobby)
            self.assertEqual(s.post(s.candidate, "/interview/accept", consent="yes").status_code, 303)
            self.assertEqual(
                s.post(
                    s.candidate, "/interview/answers", revision="0", answer0="I tested Python."
                ).status_code,
                303,
            )
            if n == 4:
                break
            self.assertEqual(
                s.post(
                    s.owner,
                    report + "/review",
                    revision="1",
                    rating0="Shown",
                    quote0="tested",
                    feedback0="Add a case.",
                    decision="Ask for a work sample",
                    note="Review complete.",
                ).status_code,
                303,
            )
            self.assertEqual(s.post(s.other, report + "/next-round", round=self.target).status_code, 404)
            self.assertEqual(s.post(s.owner, report + "/next-round", round=self.target).status_code, 303)
            self.assertEqual(s.post(s.owner, report + "/next-round", round=self.target).status_code, 303)
            s.candidate, report = self.next_candidate()
        staff = BeautifulSoup(s.get(s.owner, report).data, "html.parser")
        self.assertEqual(len(staff.select("li[value]")), 4)
        self.assertNotIn(
            "Rounds in this interview process", s.get(s.candidate, "/interview").get_data(as_text=True)
        )

    def test_late_solution_keeps_the_empty_first_submission(self):
        s=self.s
        s.post(s.owner,"/rounds/"+self.target+"/invite")
        s.candidate,report=self.next_candidate()
        s.post(s.candidate,"/interview/accept",consent="yes")
        s.post(s.candidate,"/interview/answers",revision="0",answer0="I would check.")
        self.assertEqual(s.post(s.candidate,"/interview/answers",revision="1",answer0="I would check.",
                                work0="A later solution", follow0="A later reply").status_code,303)
        rendered=BeautifulSoup(s.get(s.owner,report).data,"html.parser")
        for summary in ("First submitted follow-up","First submitted work sample"):
            self.assertEqual(rendered.find("summary",string=summary).parent.pre.text,"No answer submitted.")

    def test_work_and_follow_are_private_until_submit_and_review_uses_exact_quotes(self):
        s = self.s
        s.post(s.owner, "/rounds/" + self.target + "/invite")
        s.candidate, report = self.next_candidate()
        s.post(s.candidate, "/interview/accept", consent="yes")
        fields = {"0": {"work": "Unique work sample", "draft": "Do not share scratch", "follow": "Unit test it.", "answer": "", "at": 15}}
        draft = dict(version=0, write=str(uuid4()), index=0, elapsed=20, responses=fields, paused=True)
        self.assertEqual(self.progress(draft).json, {"version": 1})
        self.assertEqual(self.progress(draft).json, {"version": 1})
        self.assertEqual(self.progress({**draft, "elapsed": 21}).status_code, 409)
        self.assertEqual(self.progress({**draft, "responses": {"1": {"work": "extra"}}}).status_code, 400)
        self.assertNotIn("Unique work sample", s.get(s.owner, report).get_data(as_text=True))
        self.assertIn("Unique work sample", s.get(s.candidate, "/interview").get_data(as_text=True))
        form = dict(
            answer0="", work0="Unique work sample", follow0="Unit test it.", unasked1="yes", revision="0"
        )
        self.assertEqual(s.post(s.candidate, "/interview/answers", **form).status_code, 409)
        self.assertEqual(
            s.post(s.candidate, "/interview/answers", **form, draft_version="1").status_code, 303
        )
        staff = s.get(s.owner, report).get_data(as_text=True)
        self.assertIn("Unique work sample", staff)
        self.assertIn("Not asked", staff)
        self.assertNotIn("Do not share scratch", staff)
        review = dict(
            revision="1",
            rating0="Shown",
            quote0="work sample",
            feedback0="Give a result.",
            decision="Ask for a work sample",
            note="Private reviewer note.",
        )
        self.assertEqual(
            s.post(s.owner, report + "/review", **{**review, "quote0": "made up"}).status_code, 400
        )
        self.assertEqual(s.post(s.owner, report + "/review", **review).status_code, 303)
        self.assertEqual(
            s.post(s.candidate, "/interview/answers", revision="2", work0="New sample").status_code, 303
        )
        revised = s.get(s.owner, report).get_data(as_text=True)
        self.assertIn("Unique work sample", revised)
        self.assertIn("New sample", revised)
        self.assertNotIn("Private reviewer note.", revised)
