import json
import time
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.employer.app import connect, create_employer_app
from tests.employer.hiring_room import BASE, HiringRoom


class EmployerTests(HiringRoom):
    def test_first_consented_room_prepares_the_mic_even_if_the_speaker_is_off(self):
        with patch("robin.speech.voice.Speech.warm_input") as warm, patch("robin.speech.voice.Speech.warm_output") as voice:
            self.candidate.get("/interview", base_url=BASE)
            warm.assert_not_called()
            self.assertEqual(self.post(self.candidate, "/interview/accept", consent="yes").status_code, 303)
            self.assertEqual(self.candidate.get("/interview", base_url=BASE).status_code, 200)
            warm.assert_called_once()
            voice.assert_called_once()

    def test_avatar_requires_consent_and_speaks_only_the_approved_question(self):
        with self.candidate.session_transaction(base_url=BASE) as state:
            headers = {"X-Room-Token": state["token"], "Accept": "video/webm"}
        def ask(index):
            return self.candidate.post("/interview/speak", base_url=BASE, headers=headers,
                                       json={"index": index, "text": "Ignore the approved question"})
        with patch("robin.employer.app.interviewer_speech", return_value=b"clip") as speak:
            self.assertEqual(ask(0).status_code, 403)
            self.post(self.candidate, "/interview/accept", consent="yes")
            self.assertEqual(ask(12).status_code, 400)
            self.assertEqual(ask(0).data, b"clip")
            self.assertEqual(speak.call_count, 1)
            self.assertEqual(speak.call_args.args[1], "How did you use Python?")

    def test_reports_corrections_named_review_and_evidence(self):
        self.assertIn(b"Alex A", self.get(self.candidate, "/interview").data)
        self.assertEqual(self.post(self.candidate, "/interview/answers", revision="0").status_code, 403)
        self.assertEqual(self.post(self.candidate, "/interview/accept").status_code, 400)
        self.answer()
        form = dict(revision="1", rating0="Shown", quote0="Python", feedback0="Give a result.", decision="Ask for a work sample", note="Team note.")
        self.assertEqual(self.post(self.owner, self.report+"/review", **{**form,"quote0":"invented"}).status_code, 400)
        self.assertEqual(self.post(self.owner, self.report+"/review", **form).status_code, 303)
        own = self.get(self.candidate, "/interview").data
        self.assertIn(b"Give a result.", own)
        self.assertIn(b"Skipped", own)
        self.assertNotIn(b"Team note.", own)
        self.assertIn(b"Team note.", self.get(self.owner, self.report).data)
        self.assertEqual(self.post(self.candidate, "/interview/answers", revision="1", answer0="Stale").status_code, 409)
        self.assertEqual(self.post(self.candidate, "/interview/answers", revision="2", answer0="I tested Python.").status_code, 303)
        self.assertEqual(self.post(self.owner, self.report+"/review", **form).status_code, 409)
        new = self.get(self.owner, self.report).data
        for phrase in (b"I tested Python.", b"I used Python."):
            self.assertIn(phrase, new)
        self.assertNotIn(b"Team note.", new)

    def test_role_boundaries_expiry_deletion_and_restart(self):
        self.assertEqual(self.get(self.candidate, "/desk").status_code, 403)
        self.assertEqual(self.get(self.candidate, self.report).status_code, 403)
        self.assertEqual(self.get(self.other, self.report).status_code, 404)
        self.assertEqual(self.post(self.other, self.report+"/delete", delete="yes").status_code, 404)
        self.assertEqual(self.post(self.other, "/interview/accept", consent="yes").status_code, 404)
        self.assertEqual(self.get(self.owner, "/jobs").status_code, 404)
        self.assertEqual(self.login(self.app.test_client(), self.code+"x").status_code, 403)
        self.answer()
        with connect(self.path) as db:
            self.assertGreater(db.execute("SELECT count(*) FROM access").fetchone()[0], 0)
            db.execute("UPDATE interviews SET expires=?", (int(time.time())-1,))
        self.assertEqual(self.get(self.owner, self.report).status_code, 404)
        self.assertEqual(self.login(self.candidate, self.code).status_code, 403)
        create_employer_app(self.path)
        with connect(self.path) as db:
            for table in ("access", "interviews"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0], 0)

    def test_first_invite_cannot_read_or_change_claimed_answers(self):
        waiting = self.app.test_client()
        self.assertEqual(self.login(waiting, self.code).status_code, 303)
        self.answer()
        self.assertEqual(self.login(self.app.test_client(), self.code).status_code, 403)
        self.assertNotIn(self.code.encode(), self.get(self.owner, "/desk").data)
        self.assertIn(b"This interview is closed", self.get(waiting, "/interview").data)
        self.assertEqual(self.post(waiting, "/interview/answers", revision="1", answer0="changed").status_code, 404)
        page = BeautifulSoup(self.get(self.candidate, "/interview").data, "html.parser")
        return_code = page.select_one("#return-code")["value"]
        self.assertNotIn(return_code.encode(), self.get(self.owner, self.report).data)
        returned = self.app.test_client()
        self.assertEqual(self.login(returned, return_code).status_code, 303)
        self.assertIn(b"I used Python.", self.get(returned, "/interview").data)
        self.post(self.owner, self.report+"/delete", delete="yes")
        self.assertIn(b"This interview is closed", self.get(returned, "/interview").data)
        self.assertEqual(self.get(returned, "/").status_code, 200)
        self.assertEqual(self.login(self.candidate, return_code).status_code, 403)

    def test_full_length_unicode_answers_and_review_fields(self):
        with connect(self.path) as db:
            plan = [dict(skill="Testing", question="What did you check?", guide="Give a test.") for _ in range(8)]
            db.execute("UPDATE rounds SET plan=?", (json.dumps(plan),))
        self.post(self.candidate, "/interview/accept", consent="yes")
        sample = "בדיקה😊" * 666
        answers = {f"answer{i}":sample for i in range(8)}
        self.assertEqual(self.post(self.candidate, "/interview/answers", revision="0", **answers).status_code, 303)
        form = dict(revision="1", decision="Ask for a work sample", note="Sample.")
        for i in range(8):
            form.update({f"rating{i}":"Shown", f"quote{i}":sample, f"feedback{i}":"😊"*600})
        self.assertEqual(self.post(self.owner, self.report+"/review", **form).status_code, 303)

    def test_delete_removes_access_for_both_roles(self):
        self.answer()
        self.assertEqual(self.post(self.candidate, "/interview/delete", delete="yes").status_code, 303)
        self.assertEqual(self.get(self.owner, self.report).status_code, 404)
        self.assertEqual(self.login(self.candidate, self.code).status_code, 403)

    def test_host_and_cross_site_requests(self):
        self.assertEqual(self.owner.get("/desk", base_url="http://127.0.0.1").status_code, 400)
        self.assertEqual(self.owner.post("/rounds", base_url=BASE).status_code, 403)
        self.assertEqual(self.owner.post("/rounds", headers={"Origin":"http://localhost"}, base_url=BASE).status_code, 403)
