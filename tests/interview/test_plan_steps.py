import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.app import create_app
from robin.interview import plan_steps
from robin.jobs.research import build_pack
from tests.sample_plans import use_sample_model

KEY = "0123456789abcdef0123456789abcdef"


class ProgressTests(unittest.TestCase):
    def test_steps_are_kept_only_while_the_work_runs(self):
        with plan_steps.tracking(KEY):
            plan_steps.step("Waiting for the local AI")
            plan_steps.step("Writing questions: First conversation")
            self.assertEqual(plan_steps.snapshot(KEY)["steps"],
                             ["Waiting for the local AI", "Writing questions: First conversation"])
        self.assertIsNone(plan_steps.snapshot(KEY))

    def test_steps_without_a_key_are_ignored(self):
        with plan_steps.tracking(None):
            plan_steps.step("Nothing records this")
        plan_steps.step("Outside any work")
        self.assertIsNone(plan_steps.snapshot(KEY))

    def test_question_writer_reports_each_real_step(self):
        use_sample_model(self)
        steps = []
        with patch("robin.interview.plan_steps.step", side_effect=steps.append), patch("robin.jobs.research.live_reports", return_value=([], 0)):
            build_pack("Acme", "Software Engineer", "Python", online=True)
        self.assertEqual(steps, ["Checking the web for interview reports", "Waiting for the local AI",
                                 "Writing questions: First conversation", "Writing questions: Work sample",
                                 "Writing questions: Team interview", "Making the questions short and clear",
                                 "Checking the questions fit the job"])


class ProgressRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name) / "jobs.db", web_enabled=False)
        self.client = self.app.test_client()

    def form(self, **extra):
        home = BeautifulSoup(self.client.get("/").data, "html.parser")
        return {"company": "Acme", "role": "Software Engineer", "details": "Python",
                "token": home.select_one("[name=token]")["value"], "entry": home.select_one("[name=entry]")["value"], **extra}

    def add_job(self, data):
        seen = {}

        def fake_build(*args, **options):
            plan_steps.step("Writing questions: First conversation")
            seen["status"] = self.client.get("/progress/" + KEY).get_json()
            return {"reports": [], "online": False, "limited": False, "checked": "2026-12-20", "questions": []}
        with patch("robin.app.build_pack", side_effect=fake_build):
            response = self.client.post("/jobs", data=data)
        return response, seen

    def test_page_reads_the_real_steps_while_questions_are_written(self):
        response, seen = self.add_job(self.form(progress=KEY))
        self.assertEqual(response.status_code, 303)
        self.assertEqual(seen["status"]["steps"], ["Writing questions: First conversation"])
        self.assertGreaterEqual(seen["status"]["seconds"], 0)
        self.assertEqual(self.client.get("/progress/" + KEY).status_code, 404)

    def test_switch_off_and_bad_keys_track_nothing(self):
        with patch("robin.app.plan_steps.tracking", wraps=plan_steps.tracking) as tracking:
            self.add_job(self.form(progress="../../etc"))
            self.app.config["PROGRESS"] = False
            _, seen = self.add_job(self.form(progress=KEY))
        self.assertEqual([call.args for call in tracking.call_args_list], [(None,), (None,)])
        self.assertIsNone(seen["status"])


class ProgressSwitchPageTests(unittest.TestCase):
    def test_pages_tell_the_script_when_progress_is_on(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = create_app(Path(folder.name) / "jobs.db", web_enabled=False)
        client = app.test_client()
        self.assertIn(b'<body data-progress="1">', client.get("/").data)
        app.config["PROGRESS"] = False
        self.assertIn(b"<body><header>", client.get("/").data)


if __name__ == "__main__":
    unittest.main()
