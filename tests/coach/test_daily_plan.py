import unittest
from datetime import date, timedelta

from robin.coach.daily_plan import daily_plan, spoken_plan

TODAY = date(2026, 12, 20)
ROUNDS = [{"id": "one", "position": 1, "kind": "screen", "title": "First conversation"},
          {"id": "two", "position": 2, "kind": "work", "title": "Work sample"},
          {"id": "three", "position": 3, "kind": "team", "title": "Team interview"}]
LESSONS = [{"title": "RAG"}, {"title": "caching"}]


def practised(stage, day, shown=(), missing=()):
    return {"stage": stage, "day": day, "shown": list(shown), "missing": list(missing)}


def plan(days_left, rows=(), today=TODAY, lessons_today=()):
    return daily_plan(today, today + timedelta(days=days_left), ROUNDS, list(rows), LESSONS, lessons_today)


class DailyPlanTests(unittest.TestCase):
    def test_the_last_days_are_a_whole_interview_a_light_day_and_the_interview(self):
        titles = [step["title"] for step in plan(2)]
        self.assertEqual(titles, ["The whole interview", "Round 1 · First conversation", "Your interview"])

    def test_no_plan_without_a_date_or_after_the_interview(self):
        self.assertEqual(daily_plan(TODAY, None, ROUNDS, []), [])
        self.assertEqual(plan(-1), [])
        self.assertEqual(daily_plan(TODAY, TODAY, [], []), [])

    def test_the_round_you_did_not_practise_comes_first(self):
        rows = [practised("one", TODAY - timedelta(days=1)), practised("two", TODAY - timedelta(days=3))]
        self.assertEqual([step.get("stage") for step in plan(5, rows)][:2], ["three", "two"])

    def test_a_day_keeps_its_kind_of_work_when_tomorrow_comes(self):
        first = plan(9)
        for number in range(1, 7):
            later = plan(9 - number, today=TODAY + timedelta(days=number))[0]
            self.assertEqual("lesson" in later, "lesson" in first[number])

    def test_todays_step_is_done_after_practice_and_does_not_change(self):
        before = plan(5)[0]
        after = plan(5, [practised(before["stage"], TODAY)])[0]
        self.assertEqual((before["title"], before["done"]), (after["title"], False))
        self.assertTrue(after["done"])

    def test_a_lesson_is_done_when_robin_taught_it_today(self):
        lesson = plan(6)[0]
        self.assertIn(lesson["lesson"], ("RAG", "caching"))
        self.assertTrue(plan(6, lessons_today={lesson["lesson"]})[0]["done"])

    def test_the_interview_day_is_never_done_by_other_practice(self):
        self.assertFalse(plan(0, [practised(None, TODAY)])[0]["done"])

    def test_the_plan_names_your_weak_detail(self):
        rows = [practised(None, TODAY - timedelta(days=2), missing=["result"]) for _ in range(2)]
        self.assertIn("no number or clear result", plan(5, rows)[0]["why"])

    def test_at_most_a_week_is_shown(self):
        self.assertEqual(len(plan(60)), 7)

    def test_robin_says_the_plan(self):
        days = plan(5)
        self.assertEqual(spoken_plan(days, TODAY + timedelta(days=5), TODAY),
                         "Your interview is in 5 days. For today I picked this: Round 1, First conversation. ")
        self.assertEqual(spoken_plan(plan(0), TODAY, TODAY), "Your interview is today. ")
        self.assertEqual(spoken_plan([], None, TODAY), "")


if __name__ == "__main__":
    unittest.main()
