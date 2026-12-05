import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import create_app


class JobFlowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = Path(self.directory.name) / "jobs.db"
        self.app = create_app(self.db, web_enabled=True)
        self.client = self.app.test_client()

    def form(self, company="Acme"):
        home = BeautifulSoup(self.client.get("/").data, "html.parser")
        return {"company": company, "role": "Software Engineer", "details": "Python",
                "token": home.select_one("[name=token]")["value"], "entry": home.select_one("[name=entry]")["value"]}

    def test_submit_practice_reopen_offline_and_delete(self):
        data = self.form()
        with patch("research.live_reports", return_value=([], 0)) as network:
            response = self.client.post("/jobs", data={**data, "online": "on"})
            self.assertEqual(response.status_code, 303)
            url = response.location
            self.assertEqual(self.client.post("/jobs", data={**data, "online": "on"}).location, url)
            network.assert_called_once()
        reopened = create_app(self.db, web_enabled=False).test_client()
        page = reopened.get(url)
        self.assertIn(b"No recent report matched", page.data)
        self.assertIn(b"App wrote this for the job", reopened.get(url + "/practice/1").data)
        self.assertEqual(reopened.get(url + "/practice/999").status_code, 404)
        self.assertEqual(self.client.post(url + "/delete", data={"token":data["token"]}).status_code, 303)
        self.assertEqual(reopened.get(url).status_code, 404)

    def test_switches_and_validation(self):
        with patch("research.live_reports") as network:
            data = self.form()
            self.assertEqual(self.client.post("/jobs", data=data).status_code, 303)
            self.app.config["WEB_ENABLED"] = False
            self.assertEqual(self.client.post("/jobs", data={**self.form(), "online":"on"}).status_code, 303)
            network.assert_not_called()
        self.assertEqual(self.client.post("/jobs", data={**data, "role":""}).status_code, 400)
        self.assertEqual(self.client.post("/jobs", data={**data, "company":"Other"}).status_code, 409)

    def test_local_access_and_safe_rendering(self):
        data = self.form('<img src=x onerror="bad">')
        self.assertEqual(self.client.get("/", headers={"Host":"example.org"}).status_code, 400)
        self.assertEqual(self.client.post("/jobs", data={**data, "token":"bad"}).status_code, 403)
        self.assertEqual(self.client.post("/jobs", data=data, headers={"Origin":"https://example.org"}).status_code, 403)
        response = self.client.post("/jobs", data=data, follow_redirects=True)
        self.assertNotIn(b'<img src=x', response.data)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")


if __name__ == "__main__":
    unittest.main()
