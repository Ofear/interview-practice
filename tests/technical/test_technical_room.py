import json
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from robin.technical.code_runner import run_cases, same_answer
from robin.technical.coding_problems import PROBLEMS
from robin.technical.design_prompts import PROMPTS
from robin.technical.exercises import questions_for_task, work_question
from tests.practice_room import PracticeRoom


class TechnicalRooms(unittest.TestCase):
    def setUp(self):
        self.fixture = PracticeRoom()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        self.job = self.fixture.job

    def add(self, kind, key):
        page = BeautifulSoup(self.client.get(self.job).data,"html.parser")
        form = page.select_one("#round-picker form")
        data = {f["name"]:f["value"] for f in form.select('input[type=hidden]')}
        data.update(kind=kind,title="Test "+kind,exercise=key)
        return self.client.post(form["action"],data=data, follow_redirects=True)

    def test_banks_are_part_of_the_room(self):
        self.fixture.app.config["FULL_PHASES"] = False
        for kind, bank in (("coding", PROBLEMS),("design", PROMPTS)):
            for task in bank:
                self.assertEqual(len(questions_for_task(kind,task)),3)
            page = BeautifulSoup(self.add(kind,bank[0]["id"]).data,"html.parser")
            link = page.select('#rounds a[href*="/room?"]')[-1]
            room = BeautifulSoup(self.client.get(link["href"]).data,"html.parser")
            self.assertEqual(room.select_one("#room")["data-kind"],kind)
            spec = json.loads(room.select_one("#technical-data").string)
            self.assertEqual(spec["title"], bank[0]["title"])
            self.assertNotIn("tests",spec)
            self.assertNotIn("reference",spec)
            self.assertEqual([q["text"] for q in json.loads(room.select_one("#question-data").string)],
                             [q["text"] for q in questions_for_task(kind,bank[0])])
            if kind=="coding":
                el = room.select_one("#room")
                result = self.client.post(el["data-work-check"],headers={"X-Room-Token":el["data-token"]},
                    json=dict(plan=el["data-plan"],run=True,language="python",solution=bank[0]["reference"]["python"]))
                self.assertEqual(result.status_code,200)
                self.assertEqual(result.json["passed"],len(bank[0]["tests"]))
                self.assertEqual(len(result.json["examples"]),bank[0]["visible"])

    def test_invalid_task_and_disabled_feature(self):
        self.assertEqual(self.add("design","missing").status_code,400)
        self.fixture.app.config["TECHNICAL_ROUNDS"]=False
        self.assertEqual(self.add("coding",PROBLEMS[0]["id"]).status_code,400)

    def test_check_full_solution_and_score_types(self):
        a = work_question("# Solution\nreturn []")
        b = work_question('# Solution\nreturn [x for x in rows if "price" in x]')
        self.assertNotEqual(a,b)
        self.assertIn("price",b)
        self.assertFalse(same_answer(1,True))
        self.assertFalse(same_answer([False],[0]))
        with patch("robin.technical.code_runner.shutil.which",return_value=None):
            self.assertIn("error",run_cases("python","def solve(): return 1","solve",[{"args":[],"expected":1}]))
