import sqlite3
import unittest
from datetime import date

from robin.coach.practice_history import (
    compare_with_earlier, forget_practice, habit_counts, habits_in, init_practice_history, practice_rows, reminder, save_answer, weak_habits)

FIRST, SECOND = "a" * 32, "b" * 32


class PracticeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE jobs (id TEXT PRIMARY KEY)")
        self.conn.execute("INSERT INTO jobs VALUES ('job')")
        init_practice_history(self.conn)

    def save(self, run, day, *answers, pace=None):
        for place, (shown, missing) in enumerate(answers):
            save_answer(self.conn, run, place, "job", "", day, shown, missing, pace)

    def test_finds_the_details_that_an_answer_has(self):
        question = {"skill": "ownership"}
        self.assertEqual(habits_in(question, "screen", ["I built a tool. Errors fell from 40 to 5."]), (["action", "result"], []))
        self.assertEqual(habits_in(question, "screen", ["It was a nice project."]), ([], ["action", "result"]))
        self.assertEqual(habits_in(question, "coding", ["It was a nice project."]), ([], []))

    def test_your_words_are_not_in_the_memory(self):
        shown, missing = habits_in({"skill": "ownership"}, "screen", ["I built the secret Falcon tool."])
        self.save(FIRST, date(2026, 12, 1), (shown, missing))
        self.assertNotIn("Falcon", str([tuple(row) for row in self.conn.execute("SELECT * FROM practice_history")]))

    def test_tells_what_got_better_with_the_counts(self):
        self.save(FIRST, date(2026, 11, 20), ([], ["result"]), ([], ["result"]), (["result"], []))
        self.save(SECOND, date(2026, 12, 20), (["result"], []), (["result"], []))
        changes = compare_with_earlier(practice_rows(self.conn), SECOND)
        self.assertEqual(changes["better"], ["Before (last on November 20): a number or clear result in 1 of 3 answers. Now: 2 of 2."])
        self.assertEqual(changes["work"], [])

    def test_tells_what_is_still_missing(self):
        self.save(FIRST, date(2026, 12, 1), ([], ["check"]), ([], ["check"]))
        self.save(SECOND, date(2026, 12, 2), ([], ["check"]))
        self.assertIn("Next time, say how you checked it.", compare_with_earlier(practice_rows(self.conn), SECOND)["work"][0])

    def test_one_earlier_answer_is_not_enough_to_compare(self):
        self.save(FIRST, date(2026, 12, 1), ([], ["check"]))
        self.save(SECOND, date(2026, 12, 2), (["check"], []))
        self.assertEqual(compare_with_earlier(practice_rows(self.conn), SECOND), {"better": [], "work": []})

    def test_a_second_report_of_the_same_practice_counts_once_and_keeps_its_day(self):
        self.save(FIRST, date(2026, 12, 1), ([], ["check"]))
        self.save(FIRST, date(2026, 12, 3), (["check"], []))
        rows = practice_rows(self.conn)
        self.assertEqual(habit_counts(rows), {"check": (1, 1)})
        self.assertEqual(rows[0]["day"], date(2026, 12, 1))

    def test_the_weakest_habit_comes_first_and_robin_reminds_you(self):
        self.save(FIRST, date(2026, 12, 1), (["reason"], ["result"]), ([], ["reason", "result"]), (["action"], []), (["action"], []))
        self.assertEqual(weak_habits(practice_rows(self.conn)), ["result", "reason"])
        self.assertIn("no number or clear result", reminder(practice_rows(self.conn)))
        self.assertEqual(reminder([]), "")

    def test_speed_is_better_only_when_it_is_easier_to_follow(self):
        for before, now, better, work in ((190, 150, 1, 0), (140, 220, 0, 1), (130, 160, 0, 0), (175, 178, 0, 0)):
            forget_practice(self.conn)
            self.save(FIRST, date(2026, 12, 1), ([], []), pace=before)
            self.save(SECOND, date(2026, 12, 2), ([], []), pace=now)
            changes = compare_with_earlier(practice_rows(self.conn), SECOND)
            self.assertEqual((len(changes["better"]), len(changes["work"])), (better, work), (before, now))

    def test_an_old_report_does_not_use_later_practice(self):
        self.save(FIRST, date(2026, 12, 1), ([], ["check"]))
        self.save(SECOND, date(2026, 12, 9), (["check"], []), (["check"], []))
        self.assertEqual(compare_with_earlier(practice_rows(self.conn), FIRST), {"better": [], "work": []})

    def test_forgets_one_practice_or_all(self):
        self.save(FIRST, date(2026, 12, 1), ([], []))
        self.save(SECOND, date(2026, 12, 2), ([], []))
        forget_practice(self.conn, FIRST)
        self.assertEqual([row["run"] for row in practice_rows(self.conn)], [SECOND])
        forget_practice(self.conn)
        self.assertEqual(practice_rows(self.conn), [])


if __name__ == "__main__":
    unittest.main()
