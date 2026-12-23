import json
import os
import re
import unittest
from collections import Counter

from robin.technical import coding_problems
from robin.technical.code_runner import languages, run_cases
from robin.technical.coding_problems import PROBLEMS, problem_by_id
from robin.technical.design_prompts import PROMPTS, prompt_by_id, prompts_for_role

PROBLEM_KEYS = {
    "id": str, "title": str, "topic": str, "level": str, "function": str, "params": list,
    "statement": str, "examples": list, "constraints": list, "facts": list, "tests": list,
    "visible": int, "any_order": bool, "hints": list, "best": dict, "brute": dict,
    "edge_cases": list, "follow_up": str, "starter": dict, "reference": dict,
}
PROMPT_KEYS = {
    "id": str, "title": str, "for_ai_roles": bool, "brief": str, "facts": list,
    "functional": list, "non_functional": list, "estimates": list, "topics": list,
    "deep_dives": list, "trade_offs": list, "example_links": list,
}
LINK_LINE = re.compile(r"^[\w .-]+ -> [\w .-]+( : .+)?$")


def all_strings(items):
    return all(isinstance(item, str) and item.strip() for item in items)


class CodingProblemShapeTests(unittest.TestCase):
    def test_every_problem_has_every_key_with_the_right_type(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                self.assertEqual(set(problem), set(PROBLEM_KEYS))
                for key, kind in PROBLEM_KEYS.items():
                    self.assertIsInstance(problem[key], kind, key)

    def test_ids_are_unique_and_found_by_id(self):
        ids = [problem["id"] for problem in PROBLEMS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(PROBLEMS), 14)
        for problem_id in ids:
            self.assertIs(problem_by_id(problem_id)["id"], problem_id)
        self.assertIsNone(problem_by_id("no-such-problem"))

    def test_levels_are_4_easy_8_medium_2_hard(self):
        self.assertEqual(Counter(p["level"] for p in PROBLEMS), {"Easy": 4, "Medium": 8, "Hard": 2})

    def test_text_fields_have_the_asked_sizes(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                self.assertRegex(problem["id"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertRegex(problem["function"], r"^[a-z][a-z0-9_]*$")
                self.assertTrue(all_strings(problem["params"]))
                self.assertEqual(len(problem["hints"]), 3)
                self.assertTrue(all_strings(problem["hints"]))
                self.assertTrue(2 <= len(problem["constraints"]) <= 4)
                self.assertTrue(4 <= len(problem["facts"]) <= 6)
                self.assertTrue(3 <= len(problem["edge_cases"]) <= 5)
                for key in ("constraints", "facts", "edge_cases"):
                    self.assertTrue(all_strings(problem[key]), key)
                self.assertEqual(set(problem["best"]), {"time", "space"})
                self.assertEqual(set(problem["brute"]), {"time", "space"})
                self.assertEqual(problem["visible"], 2)

    def test_examples_are_the_first_two_tests(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                self.assertEqual(len(problem["examples"]), 2)
                for example, case in zip(problem["examples"], problem["tests"]):
                    self.assertEqual(set(example), {"input", "output", "why"})
                    self.assertEqual(json.loads(example["output"]), case["expected"])

    def test_tests_are_json_values_with_one_answer_each(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                self.assertTrue(10 <= len(problem["tests"]) <= 14)
                for case in problem["tests"]:
                    self.assertEqual(set(case), {"args", "expected"})
                    self.assertEqual(len(case["args"]), len(problem["params"]))
                self.assertEqual(json.loads(json.dumps(problem["tests"])), problem["tests"])

    def test_starter_and_reference_exist_for_both_languages(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                for key in ("starter", "reference"):
                    self.assertEqual(set(problem[key]), {"python", "javascript"})
                self.assertIn(f"def {problem['function']}(", problem["starter"]["python"])
                self.assertIn(f"function {problem['function']}(", problem["starter"]["javascript"])

    def test_file_stays_small(self):
        path = coding_problems.__file__
        self.assertLess(os.path.getsize(path), 250_000)


class CodingProblemRunTests(unittest.TestCase):
    def check_reference(self, language):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"], language=language):
                outcome = run_cases(language, problem["reference"][language], problem["function"],
                                    problem["tests"], problem["any_order"])
                self.assertNotIn("error", outcome)
                self.assertEqual(len(outcome["results"]), len(problem["tests"]))
                failed = [number for number, row in enumerate(outcome["results"]) if not row["passed"]]
                self.assertEqual(failed, [], str([outcome["results"][n] for n in failed])[:500])

    def test_python_references_pass_every_case(self):
        self.check_reference("python")

    def test_javascript_references_pass_every_case(self):
        if "javascript" not in languages():
            self.skipTest("node is not installed")
        self.check_reference("javascript")

    def test_python_starter_fails_at_least_one_case(self):
        for problem in PROBLEMS:
            with self.subTest(problem=problem["id"]):
                outcome = run_cases("python", problem["starter"]["python"], problem["function"],
                                    problem["tests"], problem["any_order"])
                self.assertNotIn("error", outcome)
                self.assertFalse(all(row["passed"] for row in outcome["results"]))


class DesignPromptTests(unittest.TestCase):
    def test_every_prompt_has_every_key_with_the_right_type(self):
        for prompt in PROMPTS:
            with self.subTest(prompt=prompt["id"]):
                self.assertEqual(set(prompt), set(PROMPT_KEYS))
                for key, kind in PROMPT_KEYS.items():
                    self.assertIsInstance(prompt[key], kind, key)

    def test_ids_are_unique_and_found_by_id(self):
        ids = [prompt["id"] for prompt in PROMPTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(PROMPTS), 10)
        self.assertEqual(sum(prompt["for_ai_roles"] for prompt in PROMPTS), 4)
        for prompt_id in ids:
            self.assertIs(prompt_by_id(prompt_id)["id"], prompt_id)
        self.assertIsNone(prompt_by_id("no-such-prompt"))

    def test_lists_have_the_asked_sizes(self):
        sizes = {"facts": (6, 10), "functional": (3, 5), "non_functional": (3, 5), "estimates": (2, 4),
                 "deep_dives": (3, 3), "trade_offs": (2, 2), "example_links": (4, 8)}
        for prompt in PROMPTS:
            for key, (low, high) in sizes.items():
                with self.subTest(prompt=prompt["id"], key=key):
                    self.assertTrue(low <= len(prompt[key]) <= high)
                    self.assertTrue(all_strings(prompt[key]))

    def test_topics_have_lowercase_words(self):
        for prompt in PROMPTS:
            with self.subTest(prompt=prompt["id"]):
                self.assertTrue(8 <= len(prompt["topics"]) <= 12)
                for topic in prompt["topics"]:
                    self.assertEqual(set(topic), {"name", "words", "why"})
                    self.assertTrue(topic["name"].strip() and topic["why"].strip())
                    self.assertTrue(topic["words"])
                    for word in topic["words"]:
                        self.assertTrue(word.strip())
                        self.assertEqual(word, word.lower())

    def test_example_links_use_the_board_syntax(self):
        for prompt in PROMPTS:
            for line in prompt["example_links"]:
                with self.subTest(prompt=prompt["id"], line=line):
                    self.assertRegex(line, LINK_LINE)

    def test_ai_roles_get_ai_prompts_first(self):
        self.assertTrue(prompts_for_role("Applied AI Engineer")[0]["for_ai_roles"])
        self.assertTrue(prompts_for_role("Senior ML Engineer")[0]["for_ai_roles"])
        self.assertTrue(prompts_for_role("Forward Deployed Engineer")[0]["for_ai_roles"])
        self.assertFalse(prompts_for_role("Backend Engineer")[0]["for_ai_roles"])
        self.assertFalse(prompts_for_role("Maintenance Engineer")[0]["for_ai_roles"])
        self.assertEqual(len(prompts_for_role("")), len(PROMPTS))


if __name__ == "__main__":
    unittest.main()
