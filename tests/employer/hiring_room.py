"""An employer room with one round and one applicant, for the tests that need one."""
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from robin.employer.app import create_employer_app, provision

BASE = "http://127.0.0.2"


class HiringRoom(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "hiring.db"
        self.app = create_employer_app(self.path)
        self.app.testing = True
        self.owner, self.candidate, self.other = (self.app.test_client() for _ in range(3))
        for client, company in ((self.owner, "A"), (self.other, "B")):
            self.login(client, provision(self.path, company, "Alex " + company))
        self.post(self.owner, "/rounds", role="Developer", skill0="Python", question0="How did you use Python?",
                  guide0="Explain a real example.", skill1="Testing", question1="How did you test?", guide1="Give one test.")
        desk = self.get(self.owner, "/desk")
        form = BeautifulSoup(desk.data, "html.parser").select_one('form[action$="/invite"]')
        self.post(self.owner, form["action"])
        page = BeautifulSoup(self.get(self.owner, "/desk").data, "html.parser")
        self.code = page.select_one('a[href*="#invite="]')["href"].split("#invite=")[1]
        self.report = page.select_one('a[href^="/reports/"]')["href"]
        self.assertEqual(self.login(self.candidate, self.code).status_code, 303)

    def get(self, client, path):
        return client.get(path, base_url=BASE)

    def post(self, client, path, **data):
        page = self.get(client, "/join")
        token = BeautifulSoup(page.data, "html.parser").select_one('[name="token"]')["value"]
        return client.post(path, data={**data, "token":token}, base_url=BASE)

    def login(self, client, code):
        return self.post(client, "/login", code=code)

    def answer(self):
        self.assertEqual(self.post(self.candidate, "/interview/accept", consent="yes").status_code, 303)
        self.assertEqual(self.post(self.candidate, "/interview/answers", revision="0", answer0="I used Python.").status_code, 303)
