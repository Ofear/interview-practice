import json
import sqlite3
import unittest
from uuid import uuid4

from bs4 import BeautifulSoup

from robin.interview.checkpoints import valid_snapshot
from robin.interview.rounds import SKILLS, init_rounds
from robin.technical.coding_problems import PROBLEMS
from robin.technical.design_prompts import PROMPTS
from robin.technical.exercises import add_default_rounds, questions_for_task
from tests.practice_room import PracticeRoom

CODING_KEYS = ["clarify", "approach", "code", "test", "complexity", "follow_up"]
DESIGN_KEYS = ["requirements", "estimates", "api", "data_model", "high_level", "deep_dive", "trade_offs"]
CHECKS = {"solution", "tests_ran", "tests_half", "tests_all", "numbers", "links", "topics"}
KNOWN_SKILLS = {skill for skills in SKILLS.values() for skill in skills}


class PhaseQuestions(unittest.TestCase):
    def test_every_task_gets_the_full_phases_in_order(self):
        for kind, bank, keys, minutes in (("coding", PROBLEMS, CODING_KEYS, 35), ("design", PROMPTS, DESIGN_KEYS, 43)):
            for task in bank:
                with self.subTest(task=task["id"]):
                    questions = questions_for_task(kind, task, full=True)
                    phases = [q["phase"] for q in questions]
                    self.assertEqual([p["key"] for p in phases], keys)
                    self.assertEqual([p["number"] for p in phases], list(range(1, len(keys) + 1)))
                    self.assertTrue(all(p["count"] == len(keys) for p in phases))
                    self.assertEqual(sum(p["minutes"] for p in phases), minutes)
                    for q in questions:
                        self.assertTrue(q["text"] and q["guide"])
                        self.assertIn(q["skill"], KNOWN_SKILLS)
                        self.assertEqual((q["task_id"], q["round"]), (task["id"], kind))
                        self.assertTrue(q["exercise"])
                        self.assertEqual(len(q["phase"]["signals"]), 3)
                        for signal in q["phase"]["signals"]:
                            self.assertTrue(signal["label"])
                            self.assertTrue(signal.get("words") or signal.get("check") in CHECKS)

    def test_without_the_switch_the_three_old_questions_stay(self):
        for kind, bank in (("coding", PROBLEMS), ("design", PROMPTS)):
            old = questions_for_task(kind, bank[0])
            self.assertEqual(len(old), 3)
            self.assertFalse(any("phase" in q for q in old))
            self.assertEqual(old, questions_for_task(kind, bank[0], full=False))

    def test_the_task_still_comes_from_the_first_question(self):
        questions = questions_for_task("coding", PROBLEMS[3], full=True)
        self.assertTrue(all(q["task_id"] == PROBLEMS[3]["id"] for q in questions))
        self.assertEqual(questions[-1]["text"], PROBLEMS[3]["follow_up"])
        self.assertEqual(questions_for_task("design", PROMPTS[2], full=True)[5]["text"], PROMPTS[2]["deep_dives"][0])

    def test_every_phase_plan_fits_in_45_minutes(self):
        for kind, bank in (("coding", PROBLEMS), ("design", PROMPTS)):
            for task in bank:
                total = sum(q["phase"]["minutes"] for q in questions_for_task(kind, task, full=True))
                self.assertLessEqual(total, 45, task["id"])

    def test_best_time_is_a_signal_of_the_complexity_phase(self):
        complexity = questions_for_task("coding", PROBLEMS[0], full=True)[4]["phase"]
        best = complexity["signals"][2]["words"]
        self.assertIn("O(n)", best)
        self.assertIn("linear", best)


class PhaseRooms(unittest.TestCase):
    def setUp(self):
        self.fixture = PracticeRoom()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app = self.fixture.app
        self.client = self.fixture.client
        self.job = self.fixture.job

    def add_round(self, kind, key):
        page = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        form = page.select_one("#round-picker form")
        data = {f["name"]: f["value"] for f in form.select("input[type=hidden]")}
        data.update(kind=kind, title="Phases " + kind, exercise=key)
        page = BeautifulSoup(self.client.post(form["action"], data=data, follow_redirects=True).data, "html.parser")
        return page.select('#rounds a[href*="/room?"]')[-1]["href"]

    def room(self, link):
        return BeautifulSoup(self.client.get(link).data, "html.parser")

    def test_switch_on_gives_phases_timer_and_score_area(self):
        for kind, task, count in (("coding", PROBLEMS[0], 6), ("design", PROMPTS[0], 7)):
            room = self.room(self.add_round(kind, task["id"]))
            questions = json.loads(room.select_one("#question-data").string)
            self.assertEqual(len(questions), count)
            self.assertEqual(questions, questions_for_task(kind, task, full=True))
            self.assertEqual(room.select_one("#room")["data-phases"], "1")
            self.assertTrue(room.select_one("#phase-timer").has_attr("hidden"))
            self.assertIsNotNone(room.select_one("#phase-strip"))
            self.assertIsNotNone(room.select_one("#phase-scores"))
            spec = json.loads(room.select_one("#technical-data").string)
            self.assertNotIn("tests", spec)
            self.assertNotIn("reference", spec)

    def test_phase_rounds_start_with_45_minutes_and_old_rounds_keep_30(self):
        for kind, task in (("coding", PROBLEMS[0]), ("design", PROMPTS[0])):
            room = self.room(self.add_round(kind, task["id"]))
            self.assertEqual(room.select_one("#duration option[selected]")["value"], "45")
        self.app.config["FULL_PHASES"] = False
        room = self.room(self.add_round("coding", PROBLEMS[0]["id"]))
        self.assertEqual(room.select_one("#duration option[selected]")["value"], "30")

    def test_phase_times_save_through_the_room(self):
        room = self.room(self.add_round("coding", PROBLEMS[0]["id"])).select_one("#room")
        save = room["data-save"]
        for starts, status in (([0, 1.5], 400), (["0"], 400), ([0, 61000], 200)):
            state = {**self.fixture.state, "plan": room["data-plan"], "phase": "main", "phaseStarts": starts}
            key = self.client.get(save).headers["X-Create-Key"]
            create = {"action": "create", "writeId": uuid4().hex, "createKey": key, "state": state}
            self.assertEqual(self.fixture.post(save, create).status_code, status, starts)
        self.assertEqual(self.client.get(save).json["state"]["phaseStarts"], [0, 61000])

    def test_switch_off_gives_the_old_room(self):
        self.app.config["FULL_PHASES"] = False
        room = self.room(self.add_round("coding", PROBLEMS[0]["id"]))
        self.assertEqual(len(json.loads(room.select_one("#question-data").string)), 3)
        self.assertFalse(room.select_one("#room").has_attr("data-phases"))
        self.assertIsNone(room.select_one("#phase-timer"))
        self.assertIsNone(room.select_one("#phase-scores"))

    def test_a_phase_round_opened_with_the_switch_off_has_no_timer(self):
        link = self.add_round("design", PROMPTS[0]["id"])
        self.app.config["FULL_PHASES"] = False
        room = self.room(link)
        self.assertEqual(len(json.loads(room.select_one("#question-data").string)), 7)
        self.assertFalse(room.select_one("#room").has_attr("data-phases"))
        self.assertIsNone(room.select_one("#phase-timer"))

    def test_code_check_works_in_a_phase_round(self):
        room = self.room(self.add_round("coding", PROBLEMS[0]["id"]))
        element = room.select_one("#room")
        result = self.client.post(element["data-work-check"], headers={"X-Room-Token": element["data-token"]},
                                  json=dict(plan=element["data-plan"], run=True, language="python",
                                            solution=PROBLEMS[0]["reference"]["python"]))
        self.assertEqual(result.json["passed"], len(PROBLEMS[0]["tests"]))

    def test_new_technical_jobs_get_phases_only_with_the_switch(self):
        for full, counts in ((False, [3, 3]), (True, [6, 7])):
            with self.subTest(full=full):
                conn = sqlite3.connect(":memory:")
                conn.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY)")
                init_rounds(conn)
                job = "a" * 32
                conn.execute("INSERT INTO jobs VALUES(?)", (job,))
                conn.execute("INSERT INTO practice_rounds VALUES('r1',?,1,'screen','First','[]')", (job,))
                add_default_rounds(conn, job, "Backend Engineer", [], full)
                rows = conn.execute("SELECT kind, questions FROM practice_rounds WHERE position>1 ORDER BY position").fetchall()
                self.assertEqual([kind for kind, _ in rows], ["coding", "design"])
                self.assertEqual([len(json.loads(saved)) for _, saved in rows], counts)


class SavedPhaseTimes(unittest.TestCase):
    def state(self, starts):
        return {"plan": "p", "phase": "main", "index": 1, "entries": [{"answer": "a", "tip": "t", "follow": "f",
                "followOrigin": "o", "retries": []}], "baseline": [], "background": "", "termsText": "",
                "phaseStarts": starts}

    def test_phase_starts_are_whole_numbers_or_empty(self):
        self.assertTrue(valid_snapshot(self.state([0, 61000]), 6))
        self.assertTrue(valid_snapshot(self.state([0, None, 90000, None, None, None, 200000]), 6))
        self.assertTrue(valid_snapshot({k: v for k, v in self.state([]).items() if k != "phaseStarts"}, 6))
        for bad in ([0.5], ["1"], [-1], [86400001], [0] * 8, {"0": 1}, [True]):
            with self.subTest(bad=bad):
                self.assertFalse(valid_snapshot(self.state(bad), 6))


if __name__ == "__main__":
    unittest.main()
