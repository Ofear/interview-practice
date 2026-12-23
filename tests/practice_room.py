"""A saved job with an open practice room, for the tests that need one."""
import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from bs4 import BeautifulSoup

from robin.app import create_app
from tests.sample_plans import use_sample_model

JOB = "Forward Deployed Engineer"


class PracticeRoom(unittest.TestCase):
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
