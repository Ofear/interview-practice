import json
import sqlite3
from datetime import date
from unittest.mock import patch

from tests.practice_room import PracticeRoom

TODAY = date(2026, 12, 1)
LEAD = "https://www.fdehub.org/p/one-conversation"


class SavedQuestionTests(PracticeRoom):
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
        with patch("robin.jobs.research.live_reports") as search:
            plan = self.questions(self.job)
            self.assertEqual(plan[0], source)
            self.assertEqual(plan, self.questions(self.job))
            search.assert_not_called()
        with sqlite3.connect(self.database) as db:
            stored = json.loads(db.execute("SELECT pack FROM jobs").fetchone()[0])
        self.assertEqual(stored["questions"], plan)
        self.assertEqual(stored["checked"], old["checked"])
