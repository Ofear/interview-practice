import unittest

from bs4 import BeautifulSoup

from robin.interview.checkpoints import valid_steps
from robin.technical.coding_problems import PROBLEMS
from robin.technical.design_prompts import PROMPTS
from robin.technical.shared_work import links_in, robins_part, step_question
from tests.practice_room import PracticeRoom


class SharedWorkTests(unittest.TestCase):
    def test_asks_about_the_newest_step_in_the_code(self):
        before = "def two_sum(nums):\n    pass"
        self.assertIn("“for i in range(3):” How many times", step_question("coding", before, before + "\n    for i in range(3):", []))
        self.assertIn("“return []”", step_question("coding", before, before + "\n    for i in nums:\n    return []", []))

    def test_does_not_ask_the_same_thing_twice(self):
        code = "for i in nums:"
        first = step_question("coding", "", code, [])
        self.assertEqual(step_question("coding", "", "for j in nums:", [first]), "")

    def test_says_nothing_about_comments_or_the_same_text(self):
        self.assertEqual(step_question("coding", "", "# return this\n// for later", []), "")
        self.assertEqual(step_question("coding", "return 1", "return 1", []), "")
        self.assertEqual(step_question("design", "A note", "A note\nMore notes", []), "")

    def test_asks_about_a_new_part_and_then_about_the_link(self):
        first = step_question("design", "Client -> API", "Client -> API\nAPI -> Redis cache", [])
        self.assertEqual(first, "What happens when the data in Redis cache is old?")
        self.assertEqual(step_question("design", "Client -> API", "Client -> API\nAPI -> Redis cache", [first]),
                         "What does API send to Redis cache, and what happens when Redis cache is slow?")

    def test_robin_adds_a_link_next_to_your_parts_until_the_example_is_complete(self):
        for task in PROMPTS:
            board = " -> ".join(links_in(task["example_links"][0])[0])
            for _ in range(60):
                part = robins_part("design", task, board)
                if not part:
                    break
                self.assertGreater(len(links_in(part["text"])), len(links_in(board)))
                self.assertTrue(part["text"].startswith(board))
                board = part["text"]
            self.assertIsNone(part)

    def test_a_very_long_line_still_makes_a_question_that_can_be_saved(self):
        question = step_question("design", "", "a" * 450 + " -> " + "b" * 450, [])
        self.assertTrue(valid_steps([{"question": question, "reply": "Yes."}]))

    def test_another_spelling_is_not_a_new_step(self):
        self.assertEqual(step_question("design", "client -> api", "Client -> API", []), "")

    def test_robin_uses_your_names_and_no_notes(self):
        task = {"example_links": ["client -> api : POST /links", "api -> click queue : event"]}
        self.assertEqual(robins_part("design", task, "Client -> API")["text"], "Client -> API\nAPI -> Click queue")

    def test_robin_adds_a_case_as_a_comment_and_never_code(self):
        for task in PROBLEMS:
            for language, mark in (("python", "# Robin:"), ("javascript", "// Robin:")):
                part = robins_part("coding", task, "x = 1", language)
                self.assertEqual(part["text"].splitlines()[0], "x = 1")
                self.assertTrue(all(line.startswith(mark) for line in part["text"].splitlines()[2:]), part["text"])


class SharedWorkRouteTests(PracticeRoom):
    def setUp(self):
        super().setUp()
        page = BeautifulSoup(self.client.get(self.job).data, "html.parser")
        stage = next(item for item in page.select("#rounds > details") if "Coding" in item.summary.text).a["href"]
        self.stage = stage
        self.room = BeautifulSoup(self.client.get(stage).data, "html.parser").select_one("#room")

    def step(self, **more):
        return self.post(self.room["data-work-step"], {"plan": self.room["data-plan"], "before": "", "after": "return []", "asked": [], **more})

    def test_the_room_asks_and_adds_a_part(self):
        self.assertIn("“return []”", self.step().json["question"])
        self.assertIn("# Robin: please check this case", self.step(add=True, language="python").json["text"])

    def test_wrong_input_is_refused(self):
        for wrong in ({"after": None}, {"after": "x" * 8001}, {"asked": "all"}, {"asked": ["x" * 401]}):
            self.assertEqual(self.step(**wrong).status_code, 400, wrong)
        self.assertEqual(self.step(plan="old").status_code, 409)
        self.assertEqual(self.post(self.job + "/room/work-step", {"plan": self.state["plan"], "after": "x"}).status_code, 404)

    def test_it_can_be_switched_off(self):
        self.app.config["SHARED_WORK"] = False
        self.assertEqual(self.step().status_code, 404)
        self.assertNotIn(b"data-work-step", self.client.get(self.stage).data)


if __name__ == "__main__":
    unittest.main()
