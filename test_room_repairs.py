import json
import threading
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup

import test_practice_stage
from code_runner import same_answer, run_cases
from coding_problems import PROBLEMS
from design_prompts import PROMPTS
from follow_up import grounded_probe
from job_words import apply_job_words
from practice_dialogue import practice_turn, turn_label
from technical import questions_for_task, work_question


class TimingAndWords(unittest.TestCase):
    def test_an_acknowledgement_cannot_hide_a_repeated_question(self):
        prompt = "How did you weigh an LCD screen against a simpler set of buttons?"
        model = Mock()
        model.process.poll.return_value = None
        model.lock = threading.Lock()
        data = dict(prompt=prompt, phase="main", spoken=True, waitMs=800,
                    answer="We tested both layouts. We measured how fast users found the buttons.")
        for start in ("", "I see. ", "Got it, "):
            model.call.return_value = {"choices":[{"message":{"content":start + prompt}}]}
            reply = practice_turn(model, dict(role="Designer", details=""), {"text":prompt}, data)
            self.assertNotIn(prompt, reply["say"])
        new = "I see. How did you measure the time for each layout?"
        model.call.return_value = {"choices":[{"message":{"content":new}}]}
        reply = practice_turn(model, dict(role="Designer", details=""), {"text":prompt}, data)
        self.assertEqual(reply["say"], new)

    def test_short_deadline_uses_a_result_instead_of_a_longer_aside(self):
        aside = "If there's any more information I can email you, extra."
        reply = grounded_probe("50% were particularly frustrated by that. " + aside, "")
        self.assertIn("50%", reply)
        self.assertNotIn("email", reply)
        reply = grounded_probe("Our wait fell from 3.5 seconds to 1.2 seconds. " + aside, "")
        self.assertIn("1.2 seconds", reply)
        self.assertNotIn("email", reply)
        self.assertIn("built", grounded_probe("I built the dashboard. " + aside, ""))
        self.assertEqual(grounded_probe(aside + " Is that okay?", ""), "")
        pair = grounded_probe("The rate fell from 50% to 12.5%.", "")
        self.assertIn("50% to 12.5%", pair)
        self.assertIn("twenty percent", grounded_probe("It helped twenty percent of users.", ""))

    def test_a_bad_plan_is_not_a_request_to_skip(self):
        model = Mock()
        for text in ("I would delete all the recordings and skip the test.",
                     "I am sorry, I was wrong. I would compare the calls with human labels."):
            data = dict(prompt="What would you check?", phase="follow", answer=text)
            with patch("practice_dialogue.short_model_reply") as reader:
                self.assertEqual(turn_label(model, data, text, 99, True), "answer")
                reader.assert_not_called()

    def test_corrections_need_the_job_and_context(self):
        line = "We used Fast API to deploy Arides cache with posters."
        terms = ["FastAPI", "Redis", "Postgres"]
        self.assertEqual(apply_job_words(line, terms), "We used FastAPI to deploy a Redis cache with Postgres.")
        self.assertEqual(apply_job_words(line, []), line)
        normal = "We used Python to design posters for the conference."
        self.assertEqual(apply_job_words(normal, terms), normal)
        normal = "We built a fast API in Java."
        self.assertEqual(apply_job_words(normal, terms), normal)
        self.assertEqual(apply_job_words("Zorvelio uses Typescript.", ["Zorvalio","TypeScript"]), "Zorvalio uses TypeScript.")

    def test_no_new_clock_for_a_late_answer(self):
        model = Mock()
        model.lock = threading.Lock()
        model.process.poll.return_value = None
        data = dict(answer="We launched the tool and observed the results.", prompt="What did you build?", phase="main", waitMs=0)
        result = practice_turn(model, dict(role="Engineer",details=""), {"text":data["prompt"]}, data)
        model.call.assert_not_called()
        self.assertEqual(result["move"],"probe")

    def test_interviewer_follows_a_bad_plan_and_a_correction_differently(self):
        model = Mock()
        model.process.poll.return_value = 1
        data = dict(prompt="How would you verify your results?", phase="follow", waitMs=1000)
        def reply(answer, **options):
            return practice_turn(model,dict(role="Engineer",details=""),{"text":data["prompt"]},dict(data,answer=answer,**options))
        bad = reply("I would delete all the recordings and skip the test.")
        correction = reply("I was wrong. I would compare the output with human labels.")
        self.assertEqual((bad["move"], correction["move"]), ("probe","probe"))
        self.assertNotEqual(bad["say"], correction["say"])
        self.assertEqual(reply("I was wrong about the total.",extra=True)["move"],"advance")
        self.assertEqual(reply("I would never delete the recordings.")["move"],"advance")
        self.assertEqual(reply("Wait, I need another minute to think.")["move"], "explain")


class TechnicalRooms(unittest.TestCase):
    def setUp(self):
        self.fixture = test_practice_stage.PrivatePracticeTests()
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
        with patch("code_runner.shutil.which",return_value=None):
            self.assertIn("error",run_cases("python","def solve(): return 1","solve",[{"args":[],"expected":1}]))
