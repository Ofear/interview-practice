import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.app import create_app
from robin.interview.room import box_words
from tests.sample_plans import use_sample_model


class JobFlowTests(unittest.TestCase):
    def setUp(self):
        use_sample_model(self)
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
        with patch("robin.jobs.research.live_reports", return_value=([], 0)) as network:
            response = self.client.post("/jobs", data={**data, "online": "on"})
            self.assertEqual(response.status_code, 303)
            url = response.location
            self.assertEqual(self.client.post("/jobs", data={**data, "online": "on"}).location, url)
            network.assert_called_once()
        reopened = create_app(self.db, web_enabled=False).test_client()
        page = reopened.get(url)
        self.assertIn(b"No recent report matched", page.data)
        self.assertIn(b"AI practice from the job", reopened.get(url + "/practice/1").data)
        self.assertEqual(reopened.get(url + "/practice/999").status_code, 404)
        self.assertEqual(self.client.post(url + "/delete", data={"token":data["token"]}).status_code, 303)
        self.assertEqual(reopened.get(url).status_code, 404)

    def test_switches_and_validation(self):
        with patch("robin.jobs.research.live_reports") as network:
            data = self.form()
            self.assertEqual(self.client.post("/jobs", data=data).status_code, 303)
            self.app.config["WEB_ENABLED"] = False
            self.assertEqual(self.client.post("/jobs", data={**self.form(), "online":"on"}).status_code, 303)
            network.assert_not_called()
        self.assertEqual(self.client.post("/jobs", data={**data, "role":""}).status_code, 400)
        self.assertEqual(self.client.post("/jobs", data={**data, "company":"Other"}).status_code, 409)

    def test_own_words_stay_with_the_job_and_come_first_in_the_room(self):
        data = {**self.form(), "details": "Python, SQL, API, Kubernetes, Docker, React, TypeScript, AWS, Kafka, Redis, "
                                           "GraphQL, Terraform, MongoDB, Jenkins, Grafana, Django, FastAPI, Azure"}
        with patch("robin.jobs.research.live_reports", return_value=([], 0)):
            url = self.client.post("/jobs", data=data).location
        self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": "Jest, svelte"}).status_code, 303)
        page = BeautifulSoup(self.client.get(url).data, "html.parser")
        self.assertEqual(page.select_one("#own-words-input")["value"], "Jest, svelte")
        room = BeautifulSoup(self.client.get(url + "/room").data, "html.parser")
        terms = [word.strip() for word in room.select_one("#terms")["value"].split(",")]
        self.assertEqual(terms[:2], ["Jest", "svelte"])
        self.assertEqual(len(terms), 16)
        plan = page.select_one("[name=plan]")["value"]
        with sqlite3.connect(self.db) as conn:
            fresh = json.loads(conn.execute("SELECT pack FROM jobs").fetchone()[0])
        fresh.pop("own_words")
        with patch("robin.app.build_pack", return_value=fresh):
            self.assertEqual(self.client.post(url + "/refresh", data={"token": data["token"], "plan": plan}).status_code, 303)
        again = BeautifulSoup(self.client.get(url).data, "html.parser")
        self.assertEqual(again.select_one("#own-words-input")["value"], "Jest, svelte")
        plan = again.select_one("[name=plan]")["value"]

        def save_words_meanwhile(*args, **options):
            self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": "Svelte"}).status_code, 303)
            return fresh
        with patch("robin.app.build_pack", side_effect=save_words_meanwhile):
            self.assertEqual(self.client.post(url + "/refresh", data={"token": data["token"], "plan": plan}).status_code, 303)
        latest = BeautifulSoup(self.client.get(url).data, "html.parser")
        self.assertEqual(latest.select_one("#own-words-input")["value"], "Svelte")
        self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": "<b>"}).status_code, 400)
        self.assertEqual(self.client.post(url + "/words", data={"token": "bad", "words": "Jest"}).status_code, 403)

    def test_own_words_go_to_the_copy_made_when_answers_are_saved(self):
        data = self.form()
        with patch("robin.jobs.research.live_reports", return_value=([], 0)):
            url = self.client.post("/jobs", data=data).location
        self.client.post(url + "/words", data={"token": data["token"], "words": "Jest"})
        job_id = url.rsplit("/", 1)[-1]
        with sqlite3.connect(self.db) as conn:
            fresh = json.loads(conn.execute("SELECT pack FROM jobs").fetchone()[0])
            conn.execute("INSERT INTO checkpoints VALUES (?, 'r1', 9999999999, '{}')", (job_id,))
        fresh.pop("own_words")
        plan = BeautifulSoup(self.client.get(url).data, "html.parser").select_one("[name=plan]")["value"]
        with patch("robin.app.build_pack", return_value=fresh):
            copy = self.client.post(url + "/refresh", data={"token": data["token"], "plan": plan}).location
        self.assertNotIn(job_id, copy)
        page = BeautifulSoup(self.client.get(copy).data, "html.parser")
        self.assertEqual(page.select_one("#own-words-input")["value"], "Jest")

    def test_own_words_limits_and_the_room_page(self):
        data = self.form()
        with patch("robin.jobs.research.live_reports", return_value=([], 0)):
            url = self.client.post("/jobs", data=data).location
        too_long = ", ".join(f"Word{n:02d}" + "x" * 20 for n in range(12))
        self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": too_long}).status_code, 400)
        repeated = ", ".join(["Jest", "jest"] * 9)
        self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": repeated}).status_code, 303)
        self.client.post(url + "/words", data={"token": data["token"], "words": "Jest, jest, Svelte"})
        page = BeautifulSoup(self.client.get(url).data, "html.parser")
        self.assertEqual(page.select_one("#own-words-input")["value"], "Jest, Svelte")
        room = BeautifulSoup(self.client.get(url + "/room").data, "html.parser")
        self.assertEqual(room.select_one("#terms")["data-own-words"], "Jest, Svelte")
        self.assertLessEqual(len(room.select_one("#terms")["value"]), 300)

    def test_the_room_words_stay_under_300_letters(self):
        data = {**self.form(), "details": "Python, SQL, API, Kubernetes, Docker, React, TypeScript, AWS, Kafka, Redis"}
        with patch("robin.jobs.research.live_reports", return_value=([], 0)):
            url = self.client.post("/jobs", data=data).location
        own = ", ".join(f"Own{n:02d}Name" + "x" * 14 for n in range(12))
        self.assertGreater(len(own), 290)
        self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": own}).status_code, 303)
        room = BeautifulSoup(self.client.get(url + "/room").data, "html.parser")
        value = room.select_one("#terms")["value"]
        self.assertLessEqual(len(value), 300)
        self.assertTrue(value.startswith("Own00Name"))
        self.assertIn("Own11Name", value)

    def test_box_words_drop_from_the_end(self):
        self.assertEqual(box_words(["Jest", "x" * 295, "SQL"]), ["Jest"])
        self.assertEqual(box_words(["Jest", "jest", "SQL"]), ["Jest", "SQL"])
        self.assertEqual(box_words([f"W{n}" for n in range(20)]), [f"W{n}" for n in range(16)])

    def test_saving_own_words_does_not_block_a_new_round(self):
        data = self.form()
        with patch("robin.jobs.research.live_reports", return_value=([], 0)):
            url = self.client.post("/jobs", data=data).location
        with sqlite3.connect(self.db) as conn:
            fresh = json.loads(conn.execute("SELECT pack FROM jobs").fetchone()[0])
        plan = BeautifulSoup(self.client.get(url).data, "html.parser").select_one("#rounds input[name=plan]")["value"]

        def save_words_meanwhile(*args, **options):
            self.assertEqual(self.client.post(url + "/words", data={"token": data["token"], "words": "Jest"}).status_code, 303)
            return fresh
        with patch("robin.app.build_pack", side_effect=save_words_meanwhile):
            response = self.client.post(url + "/rounds", data={"token": data["token"], "plan": plan, "kind": "team",
                                                               "title": "Extra round"})
        self.assertEqual(response.status_code, 303)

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
