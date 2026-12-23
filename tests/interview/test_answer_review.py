from datetime import date
from unittest.mock import Mock, patch

from robin.interview.answer_review import RULES, compare_answers
from robin.jobs import research
from tests.practice_room import PracticeRoom

TODAY = date(2026, 12, 1)


class AnswerReviewTests(PracticeRoom):
    def test_retry_evidence_and_missing_or_lost_detail(self):
        url = self.job + "/room/compare"
        vague, precise = "Our team worked on it.", "I built a payment check. Errors fell from 12 to 3."
        data = {"index": 1, "before": vague, "after": precise}
        result = self.post(url, data).json
        self.assertEqual(len(result["better"]), 2)
        self.assertTrue(all(item["quote"] in precise for item in result["better"]))
        with patch("robin.language_model.LocalCoach.compare", side_effect=OSError):
            lost = self.post(url, {**data, "before": precise, "after": vague}).json
            self.assertFalse(lost["better"])
            self.assertTrue(all(item["previous"] in precise for item in lost["work"]))
            self.assertEqual(self.post(url, {**data, "after": vague}).json["summary"], "The words are the same.")
            negated = self.post(url, {**data, "after": "I never built a payment check."}).json
            self.assertFalse(negated["better"])
        self.assertEqual(self.post(url, {**data, "index": -1}).status_code, 400)
        self.assertEqual(self.client.post(url, json=data).status_code, 403)
        self.assertEqual(self.post(url, {**data, "plan":"old plan"}).status_code, 409)
        self.assertEqual(self.post(self.job+"/room/feedback", {"index":1, "answer":precise, "plan":"old plan"}).status_code, 409)

    def test_model_comparison_cannot_attribute_invented_words(self):
        coach = Mock()
        coach.compare.return_value = {"action": {"earlier":"", "later":"I led the team"},
                                      "result": {"earlier":"", "later":"I doubled revenue"}}
        result = compare_answers({"text":"What did you do?", "skill":"ownership"},
                                 "The team helped.", "I listened.", coach)
        self.assertFalse(result["better"])

    def test_attribution_condition_and_negation_in_both_comparison_paths(self):
        question = {"text":"What did you do?", "skill":"ownership"}
        cases = [
            ("My colleague said, “I built a dashboard.” Our aim is to cut wait time from 40 minutes to 20.", set()),
            ("I was away from 2 to 3.", set()),
            ("I went for lunch from 2 to 3.", set()),
            ("Errors fell from twelve to three.", {"result"}),
            ("Errors fell from twelve per day to three per day.", {"result"}),
            ("Errors fell from 12 per day to 3 per day.", {"result"}),
            ("Our goal is to cut the wait from forty minutes to twenty.", set()),
            ("If I built a payment check, the team could save time.", set()),
            ("I built the database without help. Errors fell from 7 to 2.", {"action", "result"}),
            ("I did not test the old tool, but I built a new one.", {"action"}),
        ]
        for text, wanted in cases:
            coach = Mock()
            coach.compare.return_value = {"action": {"earlier":"", "later":text},
                                          "result": {"earlier":"", "later":text}}
            found = compare_answers(question, "The team helped.", text, coach)
            self.assertEqual({row["label"] for row in found["better"]},
                             {RULES[k][0] for k in wanted}, text)
        outcome = compare_answers(question, "We did the work.", "The client adopted the new tool.")
        self.assertEqual(outcome["better"][0]["label"], "You described an outcome someone could observe.")
        measured = compare_answers(question, "The client adopted the new tool.", "Errors fell from twelve per day to three per day.")
        self.assertEqual(measured["better"][0]["label"], "You added a number to your result.")
        changed = compare_answers(question, "I coded the dashboard.", "I built the dashboard.")
        self.assertFalse(changed["better"])

    def test_factual_retry_guide_needs_a_safe_step(self):
        question = next(q for q in research.build_pack("Example", "FDE", "Work with an API", False, TODAY)["questions"] if q.get("guide_url"))
        for answer in ("Idempotency key.", "I would drop the idempotency key and send a new request.",
                       "I would retry immediately with a new idempotency key."):
            coach = Mock()
            coach.compare.return_value = {"safe_retry":{"earlier":"", "later":answer}}
            result = compare_answers(question, "I would ask.", answer, coach)
            self.assertFalse(result["better"])
            self.assertIn("first request", result["work"][0]["label"])
        safe = "I would check the original ticket status before sending another request."
        self.assertEqual(compare_answers(question, "I would ask.", safe)["better"][0]["quote"], safe)

    def test_generic_job_terms_do_not_choose_a_false_domain(self):
        for role, details in [("Recruiter", "Recruit independent contractors for hotel staffing"),
                              ("Blood bank nurse", "Provide direct patient care in the blood bank. The role never handles billing or payments."),
                              ("Software Engineer", "Design PostgreSQL database tables. Our focus is database schema construction and query tuning.")]:
            questions = research.build_pack("Example", role, details, False, TODAY)["questions"]
            self.assertFalse(any("site tablet" in q["text"].lower() or "payments appear twice" in q["text"] for q in questions))
