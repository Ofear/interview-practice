import json
import unittest
from uuid import uuid4

from bs4 import BeautifulSoup

from tests.employer.hiring_room import BASE, HiringRoom


class HiringRoundTests(unittest.TestCase):
    def setUp(self):
        self.s = HiringRoom()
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
            "/interview/progress", base_url=BASE, json=payload, headers={"X-Room-Token": token}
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
